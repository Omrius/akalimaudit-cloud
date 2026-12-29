"""Parseur Grand Livre Sage 100 Cloud.

Supporte :
- le format "brut" à colonnes fixes (export texte/Excel sans en-tête) :
  Compte | Date (JJMMAA) | Journal | N° pièce | Libellé | Lettrage | Débit | Crédit | Solde progressif
- les éditions avec en-têtes de colonnes (détection automatique + mapping manuel) ;
- les éditions avec ruptures par compte (ligne "Compte 34552100 ...") et lignes de totaux.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from app.core.dates import parse_date
from app.core.money import ZERO, parse_amount
from app.ingestion.models import Entry, ParseReport
from app.ingestion.readers import read_rows
from app.engines.qualite import extra_decimals

FIELDS = ["account", "date", "journal", "piece", "libelle", "lettrage", "debit", "credit",
          "solde", "montant", "sens", "date_piece", "date_echeance", "account_label"]

HEADER_SYNONYMS = {
    "account": ["n compte", "no compte", "numero compte", "compte general", "compte", "n° compte", "cpt"],
    "account_label": ["intitule compte", "intitule du compte", "libelle compte"],
    "date": ["date ecriture", "date", "date compta", "date comptable"],
    "date_piece": ["date piece", "date facture", "date doc"],
    "date_echeance": ["date echeance", "echeance"],
    "journal": ["code journal", "journal", "jnl", "jl"],
    "piece": ["n piece", "no piece", "numero piece", "n facture", "piece", "reference", "ref"],
    "libelle": ["libelle ecriture", "libelle", "intitule"],
    "lettrage": ["lettrage", "let", "lettre"],
    "debit": ["debit", "mouvement debit", "montant debit"],
    "credit": ["credit", "mouvement credit", "montant credit"],
    "solde": ["solde", "solde progressif", "cumul"],
    "montant": ["montant", "montant signe"],
    "sens": ["sens", "d/c"],
}

SAGE_RAW_PROFILE = {"account": 0, "date": 1, "journal": 2, "piece": 3, "libelle": 4,
                    "lettrage": 5, "debit": 6, "credit": 7, "solde": 8}

TOTAL_RE = re.compile(r"(?i)\b(sous[- ]?total|total( compte| general| journal| classe)?|report|a reporter|solde (au|du))\b")
ACCOUNT_RE = re.compile(r"^\d{4,12}[A-Z0-9]*$")
JOURNAL_RE = re.compile(r"^[A-Z0-9][A-Z0-9\-_ ]{0,9}$")
RUPTURE_RE = re.compile(r"(?i)^\s*(?:compte|cpt)\s*[:\-]?\s*(\d{4,12})\s*(.*)$")


def _norm(s) -> str:
    s = "" if s is None else str(s)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[°ºn]\s*°", "n", s)
    return re.sub(r"[^a-z0-9/ ]+", " ", s).strip()


def _cell(row, idx):
    if idx is None or idx >= len(row):
        return None
    v = row[idx]
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


def _txt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def detect_header(rows: list[list], max_scan: int = 40) -> tuple[int | None, dict]:
    """Cherche une ligne d'en-tête ; retourne (index, mapping champ->colonne)."""
    best = (None, {}, 0)
    for i, row in enumerate(rows[:max_scan]):
        mapping: dict = {}
        for j, cell in enumerate(row):
            n = _norm(cell)
            if not n:
                continue
            for fld, syns in HEADER_SYNONYMS.items():
                if fld in mapping:
                    continue
                if any(n == s for s in syns):
                    mapping[fld] = j
                    break
        score = len(mapping)
        if score >= 4 and ("debit" in mapping or "montant" in mapping) and score > best[2]:
            best = (i, mapping, score)
    return best[0], best[1]


def looks_like_raw_sage(rows: list[list]) -> bool:
    sample = [r for r in rows[:200] if any(c not in (None, "") for c in r)]
    if not sample:
        return False
    ok = 0
    for r in sample:
        if len(r) >= 8 and ACCOUNT_RE.match(_txt(r[0])) and parse_date(_cell(r, 1)) and JOURNAL_RE.match(_txt(r[2]).upper()):
            ok += 1
    return ok / len(sample) > 0.6


def parse_gl(path: str | Path, data: bytes | None = None, mapping: dict | None = None) -> tuple[list[Entry], ParseReport]:
    rows, fmt, enc = read_rows(path, data)
    report = ParseReport(source=Path(path).name, fmt=fmt, encoding=enc, rows_total=len(rows))
    start = 0
    if mapping:
        report.mapping = dict(mapping)
        report.mapping["_profil"] = "manuel"
    elif looks_like_raw_sage(rows):
        mapping = dict(SAGE_RAW_PROFILE)
        report.mapping = {**mapping, "_profil": "sage_brut_9_colonnes"}
    else:
        hdr, mapping = detect_header(rows)
        if hdr is None:
            raise ValueError("Colonnes non reconnues : fournir un mapping manuel (assistant de mapping).")
        start = hdr + 1
        report.mapping = {**mapping, "_profil": "entete_detectee", "_ligne_entete": hdr + 1}

    entries: list[Entry] = []
    current_account, current_label = None, ""
    for i in range(start, len(rows)):
        row = rows[i]
        if not any(c not in (None, "") for c in row):
            report.skip("ligne vide")
            continue
        joined = " ".join(_txt(c) for c in row if c not in (None, ""))
        acc_raw = _txt(_cell(row, mapping.get("account")))
        d = parse_date(_cell(row, mapping.get("date")))
        m = RUPTURE_RE.match(joined)
        if m and d is None:
            current_account, current_label = m.group(1), m.group(2).strip()
            report.skip("rupture compte")
            continue
        if TOTAL_RE.search(joined) and (d is None or not acc_raw):
            report.skip("total / sous-total")
            continue
        if d is None:
            if ACCOUNT_RE.match(acc_raw) and not any(_cell(row, mapping.get(k)) for k in ("debit", "credit", "montant")):
                current_account, current_label = acc_raw, _txt(_cell(row, mapping.get("account_label")))
                report.skip("rupture compte")
            else:
                report.skip("en-tête / pied d'état")
            continue
        account = acc_raw if ACCOUNT_RE.match(acc_raw) else current_account
        if not account:
            report.skip("compte introuvable")
            continue
        raw_d, raw_c = _cell(row, mapping.get("debit")), _cell(row, mapping.get("credit"))
        if (extra_decimals(raw_d) or extra_decimals(raw_c)) and len(report.quality) < 200:
            report.quality.append({"code": "GL_DECIMALES", "message": f"Ligne {i + 1} : montant à plus de 2 décimales ({raw_d or raw_c}) — arrondi à 2 décimales",
                                   "details": {"ligne": i + 1, "brut": str(raw_d or raw_c)}})
        debit = parse_amount(raw_d) or ZERO
        credit = parse_amount(raw_c) or ZERO
        if "montant" in mapping and debit == ZERO and credit == ZERO:
            mt = parse_amount(_cell(row, mapping.get("montant"))) or ZERO
            sens = _txt(_cell(row, mapping.get("sens"))).upper()[:1]
            if sens == "C" or (not sens and mt < 0):
                credit = abs(mt)
            else:
                debit = abs(mt)
        if debit < 0:  # montants négatifs dans une colonne -> inverser le sens
            debit, credit = ZERO, credit - debit
        if credit < 0:
            credit, debit = ZERO, debit - credit
        if debit == ZERO and credit == ZERO:
            report.skip("montant nul")
            continue
        entries.append(Entry(
            line_no=i + 1,
            account=account,
            date=d,
            journal=_txt(_cell(row, mapping.get("journal"))).upper() or "?",
            piece=_txt(_cell(row, mapping.get("piece"))),
            libelle=_txt(_cell(row, mapping.get("libelle"))),
            lettrage=_txt(_cell(row, mapping.get("lettrage"))),
            debit=debit, credit=credit,
            date_piece=parse_date(_cell(row, mapping.get("date_piece"))),
            date_echeance=parse_date(_cell(row, mapping.get("date_echeance"))),
            account_label=_txt(_cell(row, mapping.get("account_label"))) or (current_label if account == current_account else ""),
        ))
    report.rows_kept = len(entries)
    report.quality = report.quality + quality_checks(entries)
    return entries, report


def quality_checks(entries: list[Entry]) -> list[dict]:
    """Doublons potentiels et saisies tardives (pièce antérieure saisie après des pièces plus récentes)."""
    out = []
    sig = Counter((e.account, e.date, e.journal, e.piece, e.libelle, e.debit, e.credit) for e in entries)
    for k, n in sig.items():
        if n > 1:
            out.append({"code": "GL_DOUBLON", "message": f"Ligne présente {n} fois : compte {k[0]} {k[2]} pièce {k[3]} « {k[4]} »",
                        "details": {"compte": k[0], "date": k[1].isoformat(), "journal": k[2], "piece": k[3], "debit": str(k[5]), "credit": str(k[6])}})
    # saisies tardives : dans un journal, pièce de numéro supérieur mais date nettement antérieure au mois courant
    by_j = defaultdict(dict)
    for e in entries:
        if e.piece.isdigit():
            by_j[e.journal].setdefault(int(e.piece), e.date)
    for j, pieces in by_j.items():
        if j in ("RAN", "AN"):
            continue
        seq = sorted(pieces.items())
        max_date = None
        for num, d in seq:
            if max_date and (max_date - d).days > 31:
                out.append({"code": "GL_SAISIE_TARDIVE",
                            "message": f"Journal {j} pièce {num} datée du {d:%d/%m/%Y}, saisie après des pièces du {max_date:%d/%m/%Y}",
                            "details": {"journal": j, "piece": num, "date": d.isoformat(), "date_max_precedente": max_date.isoformat()}})
            max_date = d if max_date is None or d > max_date else max_date
    return out


def entity_from_filename(name: str) -> str:
    """'GL FOCUS-M 2026.xlsx' -> 'FOCUS-M'."""
    stem = Path(name).stem
    # « FOCUS-M_GL V-28.12.2026 » : la société précède la mention GL
    m = re.match(r"(?i)^(.+?)[ _-]+(gl|grand[ _-]?livre)\b", stem)
    if m and not re.match(r"(?i)^(gl|grand[ _-]?livre)\b", stem):
        stem = m.group(1)
    stem = re.sub(r"(?i)^(gl|grand[ _-]?livre)[ _-]+", "", stem)
    stem = re.sub(r"(?i)[ _-]+v[ _-]*\d{1,2}[./-]\d{1,2}[./-]\d{2,4}$", "", stem)  # « V-28.12.2026 »
    stem = re.sub(r"[ _-]+(19|20)\d{2}$", "", stem)
    return stem.strip(" _-").upper() or "ENTITE"
