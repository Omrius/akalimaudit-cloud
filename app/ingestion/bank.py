"""Parseur de relevés bancaires (CSV / XLSX / PDF tabulaire)."""
from __future__ import annotations

import re
from collections import Counter
from decimal import Decimal
from pathlib import Path

from app.core.dates import parse_date
from app.core.money import ZERO, parse_amount
from app.ingestion.models import BankLine, ParseReport
from app.ingestion.readers import read_rows
from app.engines.qualite import extra_decimals
from app.ingestion.sage_gl import _norm, _cell, _txt

BANK_SYNONYMS = {
    "date_operation": ["date operation", "date op", "date", "date opera", "date d operation", "date comptable"],
    "date_valeur": ["date valeur", "valeur", "date val"],
    "libelle": ["libelle", "libelle operation", "description", "operation", "designation", "nature operation", "motif"],
    "reference": ["reference", "ref", "n piece", "numero"],
    "debit": ["debit", "debit mad", "debit dh", "montant debit", "retrait", "sorties"],
    "credit": ["credit", "credit mad", "credit dh", "montant credit", "versement", "entrees"],
    "montant": ["montant", "montant mad"],
    "solde": ["solde", "solde mad", "solde progressif"],
}


def detect_bank_header(rows):
    best = (None, {}, 0)
    for i, row in enumerate(rows[:60]):
        mapping = {}
        for j, cell in enumerate(row):
            n = _norm(cell)
            if not n:
                continue
            for fld, syns in BANK_SYNONYMS.items():
                if fld not in mapping and n in syns:
                    mapping[fld] = j
                    break
        if "date_operation" in mapping and ("debit" in mapping or "montant" in mapping) and len(mapping) > best[2]:
            best = (i, mapping, len(mapping))
    return best[0], best[1]


def releve_to_lines(rel, source: str) -> tuple[list[BankLine], ParseReport]:
    """Relevé lu par OCR (app.ingestion.releve_ocr) → lignes bancaires + rapport de qualité."""
    from app.ingestion import releve_ocr
    rep = ParseReport(source=source, fmt="pdf (conversion automatique)", rows_total=len(rel.ops))
    rep.mapping = {"conversion": "OCR", "banque": rel.banque, "rib": rel.compte, "statut_conversion": rel.statut,
                   "debut": rel.debut and rel.debut.isoformat(), "fin": rel.fin and rel.fin.isoformat(),
                   "solde_initial": None if rel.solde_initial is None else str(rel.solde_initial)}
    lines, solde = [], rel.solde_initial
    for i, o in enumerate(rel.ops, 1):
        if o.debit == ZERO and o.credit == ZERO:
            rep.skip("montant illisible")
            continue
        if solde is not None:
            solde = solde + o.credit - o.debit
        lines.append(BankLine(line_no=i, date_operation=o.date_operation, date_valeur=o.date_valeur, libelle=o.libelle,
                              debit=o.debit, credit=o.credit,
                              solde=solde if rel.statut in ("Contrôlé", releve_ocr.STATUT_ECART) else None))
    rep.rows_kept = len(lines)
    _ocr_quality(rep, source, rel.statut, rel.controles,
                 sum(1 for o in rel.ops if not o.lisible), sum(1 for o in rel.ops if o.corrige))
    rep.quality += bank_quality(lines)
    return lines, rep


def _ocr_quality(rep: ParseReport, source: str, statut: str, controles: list, illisibles: int, corriges: int) -> None:
    if statut and statut != "Contrôlé":
        rep.quality.append({"code": "BQ_CONVERSION_A_VERIFIER",
                            "message": f"Relevé {source} converti depuis un PDF scanné : {statut.lower()} — "
                                       + ("; ".join(controles[:3]) or "totaux imprimés non retrouvés"),
                            "details": {"fichier": source, "statut": statut, "controles": controles[:10]}})
    if illisibles:
        rep.quality.append({"code": "BQ_CONVERSION_A_VERIFIER",
                            "message": f"Relevé {source} : {illisibles} montant(s) illisible(s) sur le scan, à saisir à la main",
                            "details": {"fichier": source, "illisibles": illisibles}})
    if corriges:
        rep.warnings.append(f"{corriges} montant(s) corrigé(s) grâce aux totaux imprimés du relevé")


def _xlsx_conversion_info(data: bytes) -> tuple[str | None, list]:
    """Fichier produit par la conversion automatique : statut et contrôles (onglet « Contrôles »)."""
    import io
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        return None, []
    try:
        if "Contrôles" not in wb.sheetnames:
            return None, []
        statut, ctl, info = None, [], {}
        for r in wb["Contrôles"].iter_rows(values_only=True):
            if r and r[0] == "Statut":
                statut = r[1]
            elif r and r[0] == "Contrôle":
                ctl.append(r[1])
            elif r and r[0] in ("Banque", "Compte (RIB)") and r[1]:
                info["banque" if r[0] == "Banque" else "rib"] = str(r[1])
        ctl.append(info)
        return statut, ctl
    finally:
        wb.close()


def parse_bank(path: str | Path, data: bytes | None = None, mapping: dict | None = None) -> tuple[list[BankLine], ParseReport]:
    if Path(path).suffix.lower() == ".pdf" and not mapping:
        lines, rep = _parse_pdf_statement(path, data)
        if lines is not None:
            return lines, rep
    rows, fmt, enc = read_rows(path, data)
    report = ParseReport(source=Path(path).name, fmt=fmt, encoding=enc, rows_total=len(rows))
    if mapping:
        hdr = -1
    else:
        hdr, mapping = detect_bank_header(rows)
        if hdr is None:
            raise ValueError("En-têtes du relevé non reconnus : fournir un mapping manuel.")
    report.mapping = {**mapping, "_ligne_entete": hdr + 1}
    lines: list[BankLine] = []
    for i in range(hdr + 1, len(rows)):
        row = rows[i]
        d = parse_date(_cell(row, mapping.get("date_operation")))
        lib = _txt(_cell(row, mapping.get("libelle")))
        if d is None:
            # libellé sur plusieurs lignes : concaténer à la ligne précédente
            if lines and lib and not any(_cell(row, mapping.get(k)) for k in ("debit", "credit", "montant")):
                lines[-1].libelle = (lines[-1].libelle + " " + lib).strip()
                report.skip("suite de libellé")
            else:
                report.skip("hors opération (en-tête, solde, total)")
            continue
        if re.search(r"(?i)\b(solde (initial|final|precedent|au)|ancien solde|nouveau solde|total)\b", _norm(lib)):
            report.skip("ligne de solde/total")
            continue
        raw_d, raw_c = _cell(row, mapping.get("debit")), _cell(row, mapping.get("credit"))
        if extra_decimals(raw_d) or extra_decimals(raw_c):
            report.quality.append({"code": "BQ_DECIMALES", "message": f"Relevé ligne {i + 1} : montant à plus de 2 décimales ({raw_d or raw_c})",
                                   "details": {"ligne": i + 1, "brut": str(raw_d or raw_c)}})
        debit = parse_amount(raw_d) or ZERO
        credit = parse_amount(raw_c) or ZERO
        if "montant" in mapping and debit == ZERO and credit == ZERO:
            mt = parse_amount(_cell(row, mapping.get("montant"))) or ZERO
            debit, credit = (-mt, ZERO) if mt < 0 else (ZERO, mt)
        if not lib.upper().startswith("ÉCART DE CONVERSION"):  # la ligne d'écart de conversion peut être négative
            debit, credit = abs(debit), abs(credit)
        if debit == ZERO and credit == ZERO:
            report.skip("montant nul")
            continue
        lines.append(BankLine(
            line_no=i + 1, date_operation=d, date_valeur=parse_date(_cell(row, mapping.get("date_valeur"))),
            libelle=lib, debit=debit, credit=credit, solde=parse_amount(_cell(row, mapping.get("solde"))),
            reference=_txt(_cell(row, mapping.get("reference"))),
        ))
    report.rows_kept = len(lines)
    if fmt == "xlsx" and data is not None:
        statut, ctl = _xlsx_conversion_info(data)
        if ctl and isinstance(ctl[-1], dict):
            report.mapping.update(ctl.pop())
        if statut:
            lect = next((j for j, c in enumerate(rows[hdr] if hdr >= 0 else []) if _norm(c) == "lecture"), None)
            ill = sum(1 for r in rows[hdr + 1:] if lect is not None and len(r) > lect and r[lect] == "Montant illisible")
            report.mapping["statut_conversion"] = statut
            _ocr_quality(report, report.source, statut, ctl, ill, 0)
    report.quality = report.quality + bank_quality(lines)
    return lines, report


def _parse_pdf_statement(path, data):
    """PDF de relevé bancaire : extraction tabulaire impossible ou scan → conversion automatique (OCR contrôlé)."""
    import tempfile
    from app.ingestion import releve_ocr
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "releve.pdf"
        f.write_bytes(data if data is not None else Path(path).read_bytes())
        if releve_ocr.native_words(f) is None and not releve_ocr.available():
            raise ValueError("Relevé PDF scanné : la conversion automatique (OCR) n'est pas installée sur ce serveur. "
                             "Déposez la version Excel du relevé.")
        try:
            rel = releve_ocr.convert(f, Path(path).name)
        except RuntimeError as e:
            raise ValueError(str(e)) from e
    if not rel.ops:
        return None, None
    return releve_to_lines(rel, Path(path).name)


def bank_quality(lines: list[BankLine]) -> list[dict]:
    out = []
    sig = Counter((l.date_operation, l.libelle, l.debit, l.credit) for l in lines)
    for k, n in sig.items():
        if n > 1:
            out.append({"code": "BQ_DOUBLON", "message": f"Opération présente {n} fois : {k[0]:%d/%m/%Y} « {k[1]} » {k[2] or k[3]} DH",
                        "details": {"date": k[0].isoformat(), "libelle": k[1]}})
    prev = None
    for l in lines:
        if l.solde is not None and prev is not None and prev.solde is not None:
            expected = prev.solde + l.credit - l.debit
            if abs(expected - l.solde) > Decimal("0.01"):
                out.append({"code": "BQ_RUPTURE_SOLDE",
                            "message": f"Rupture de séquence ligne {l.line_no} : solde attendu {expected}, lu {l.solde}",
                            "details": {"ligne": l.line_no, "attendu": str(expected), "lu": str(l.solde)}})
        prev = l
    return out
