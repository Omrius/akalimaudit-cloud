"""Fichiers de vérification TVA de l'équipe (classeurs « TVA <SOCIÉTÉ> <MM-AA> VF.xlsx »).

Chaque classeur contient, pour une période, deux relevés au format de la déclaration :
- « DEC … » / « DECAISS » : relevé des déductions (n° facture, date, fournisseur, IF, ICE, nature, HT, taux, TVA, TTC,
  mode et date de règlement) ;
- « ENC … » / « ENCAISS » : relevé des encaissements clients (facture, client, ICE, HT, taux, TVA, TTC, mode et date
  d'encaissement).
Les classeurs gardent souvent des onglets d'anciennes périodes : seuls ceux de la période du fichier sont retenus.
Les autres onglets (relevé bancaire pointé, GL caisse…) sont ignorés.
"""
from __future__ import annotations

import io
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app.core.money import ZERO, q


@dataclass
class LigneTVA:
    sens: str                 # DED (déduction) | ENC (TVA exigible sur encaissement)
    numero: str
    date_facture: date | None
    tiers: str
    identifiant_fiscal: str
    ice: str
    nature: str
    ht: Decimal
    taux: Decimal | None      # en %, ex. 20
    tva: Decimal
    ttc: Decimal
    mode: str
    date_reglement: date | None
    onglet: str = ""
    ligne: int = 0

    def to_dict(self) -> dict:
        d = asdict(self)
        for k, v in d.items():
            if isinstance(v, (date, Decimal)):
                d[k] = str(v)
        return d


@dataclass
class PeriodeTVA:
    periode: str              # « 2026-10 » (mensuel) ou « 2026-T3 » (trimestriel)
    debut: date
    fin: date
    deductions: list[LigneTVA] = field(default_factory=list)
    encaissements: list[LigneTVA] = field(default_factory=list)
    total_ded_imprime: Decimal | None = None
    total_enc_imprime: Decimal | None = None
    onglets: list[str] = field(default_factory=list)
    credit_imprime: Decimal | None = None   # « Crédit à reporter » imprimé sur le relevé des déductions


# ---------------------------------------------------------------- utilitaires
def _norm(s) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9%]+", " ", s).strip()


def _dec(v) -> Decimal | None:
    if v is None or v == "" or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return Decimal(repr(float(v))).quantize(Decimal("0.01"))
    s = str(v).replace("\xa0", "").replace(" ", "").replace(",", ".")
    try:
        return Decimal(s).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def _date(v, xls_mode: int | None = None) -> date | None:
    if v is None or v == "":
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, (int, float)) and 30000 < v < 60000:  # date série Excel (.xls)
        return date(1899, 12, 30) + timedelta(days=int(v))
    m = re.search(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2,4})", str(v))
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y = y + 2000 if y < 100 else y
        try:
            return date(y, mo, d)
        except ValueError:
            return None
    return None


def _txt(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).replace("\xa0", " ").strip()


def _end_of_month(y: int, m: int) -> date:
    return (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1))


def period_of(debut: date, fin: date) -> str:
    months = (fin.year - debut.year) * 12 + fin.month - debut.month + 1
    if months >= 3:
        return f"{debut.year}-T{(debut.month - 1) // 3 + 1}"
    return f"{debut.year}-{debut.month:02d}"


def period_bounds(p: str) -> tuple[date, date]:
    y, k = p.split("-")
    y = int(y)
    if k.startswith("T"):
        t = int(k[1:])
        return date(y, 3 * t - 2, 1), _end_of_month(y, 3 * t)
    m = int(k)
    return date(y, m, 1), _end_of_month(y, m)


def months_of(p: str) -> list[str]:
    d, f = period_bounds(p)
    out, y, m = [], d.year, d.month
    while (y, m) <= (f.year, f.month):
        out.append(f"{y}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def file_period(name: str) -> str | None:
    """Période indiquée dans le nom du fichier : « 10-26 », « 01-2026 », « 3TRIM-26 », « T1-2026 », « 2 TRIM 2026 »."""
    n = _norm(Path(name).stem).upper()
    m = re.search(r"\b(?:T\s?([1-4])|([1-4])\s?(?:T|TRIM)|TRIM\s?T?([1-4]))\b[\s-]*(?:(20\d{2})|(\d{2}))?", n.replace("-", " "))
    if m and ("TRIM" in n or re.search(r"\b[1-4]T\b|\bT[1-4]\b", n)):
        t = int(m.group(1) or m.group(2) or m.group(3))
        yy = m.group(4) or (("20" + m.group(5)) if m.group(5) else None)
        if not yy:
            y2 = re.search(r"\b(20\d{2})\b", n) or re.search(r"\b(\d{2})\b(?!.*\d)", n)
            yy = y2.group(1) if y2 and len(y2.group(1)) == 4 else ("20" + y2.group(1) if y2 else None)
        if yy:
            return f"{int(yy)}-T{t}"
    for mm, yy in reversed(re.findall(r"(?=\b(\d{2})\s(20\d{2}|\d{2})\b)", n.replace("-", " ").replace("_", " "))):
        y = int(yy)
        y = y + 2000 if y < 100 else y
        if 1 <= int(mm) <= 12 and 2015 <= y <= 2099:
            return f"{y}-{int(mm):02d}"
    return None


def version_rank(name: str) -> int:
    """VF > V3 > V2 > V1 > sans mention ; copies de récupération automatique en dernier."""
    n = name.upper()
    if "RÉCUPÉRATION" in n or "RECUPERATION" in n:
        return 0
    if re.search(r"\bVF\b|VF[-_ .]", n + " "):
        return 100
    m = re.search(r"\bV(\d+)\b", n)
    return 10 + int(m.group(1)) if m else 5


# ---------------------------------------------------------------- lecture
def _sheets(name: str, data: bytes):
    """[(nom d'onglet, lignes)] pour .xlsx/.xlsm et .xls."""
    suf = Path(name).suffix.lower()
    if suf == ".xls":
        import xlrd
        wb = xlrd.open_workbook(file_contents=data)
        for s in wb.sheets():
            yield s.name, [s.row_values(i) for i in range(s.nrows)]
        return
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            # une mise en forme appliquée à des colonnes entières déclare un million de lignes vides : on s'arrête
            # après 300 lignes vides consécutives (protège la mémoire du serveur)
            rows, empty = [], 0
            for r in ws.iter_rows(values_only=True):
                if any(v not in (None, "") for v in r):
                    empty = 0
                    rows.append(list(r))
                else:
                    empty += 1
                    if empty > 300:
                        break
                    rows.append([])
            yield ws.title, rows
    finally:
        wb.close()


COLS = {
    "numero": ("n facture", "nfacture", "n de facture", "facture", "n"),
    "date_facture": ("date", "date facture", "date de facture"),
    "tiers": ("fournisseurs", "fournisseur", "clients", "client"),
    "identifiant_fiscal": ("identifiant fiscal", "if"),
    "ice": ("ice",),
    "nature": ("nature exacte du bien ou du service", "designation des biens et services", "nature", "designation"),
    "ht": ("montant h t", "montant ht"),
    "taux": ("% tva", "taux", "taux tva"),
    "tva": ("montant t v a", "montant tva"),
    "ttc": ("montant t t c", "montant ttc"),
    "mode": ("mode de reglement", "mode d encaissement", "mode de paiement"),
    "date_reglement": ("date de reglement", "date d encaissement", "date de paiement", "date reglement"),
}


def _header(rows) -> tuple[int, str, dict] | None:
    for i, r in enumerate(rows[:40]):
        cells = [_norm(c) for c in r]
        has = set(cells)
        if not ({"montant t v a", "montant tva", "montant t t c", "montant ttc"} & has):
            continue
        sens = "DED" if ({"fournisseurs", "fournisseur"} & has) else "ENC" if ({"clients", "client"} & has) else None
        if not sens:
            continue
        idx = {}
        for j, c in enumerate(cells):
            for key, names in COLS.items():
                if c in names and key not in idx:
                    if key == "date_facture" and "date_facture" in idx:
                        continue
                    idx[key] = j
                    break
        # « Facture » sur deux colonnes (sous-en-tête « N° | Date ») dans les relevés d'encaissements
        if i + 1 < len(rows):
            sub = [_norm(c) for c in rows[i + 1]]
            for j, c in enumerate(sub):
                if c in ("n", "n facture") and "numero" in idx and j >= idx["numero"]:
                    idx["numero"] = j
                elif c == "date" and "date_facture" not in idx:
                    idx["date_facture"] = j
        if "tva" not in idx and "taux" in idx:  # en-tête « Montant T.V.A. » écrasé par un montant
            idx["tva"] = idx["taux"] + 1
        if "date_facture" not in idx and "numero" in idx:
            nxt = idx["numero"] + 1
            if nxt not in idx.values():
                idx["date_facture"] = nxt
        return i, sens, idx
    return None


def _period_row(rows) -> tuple[date, date] | None:
    for r in rows[:6]:
        if any(_norm(c).startswith("periode") for c in r):
            ds = [_date(c) for c in r if not isinstance(c, str)]
            ds = [d for d in ds if d]
            if len(ds) >= 2:
                return ds[0], ds[1]
    return None


def _sheet_period(title: str) -> str | None:
    t = _norm(title).upper()
    m = re.search(r"\bT\s?([1-4])\s(20\d{2}|\d{2})\b", t)
    if m:
        y = int(m.group(2))
        return f"{y + 2000 if y < 100 else y}-T{m.group(1)}"
    m = re.search(r"\b(\d{2})\s(20\d{2}|\d{2})\b", t)
    if m and 1 <= int(m.group(1)) <= 12:
        y = int(m.group(2))
        return f"{y + 2000 if y < 100 else y}-{int(m.group(1)):02d}"
    return None


def parse_workbook(name: str, data: bytes) -> list[PeriodeTVA]:
    target = file_period(name)
    found: dict[str, PeriodeTVA] = {}
    for title, rows in _sheets(name, data):
        h = _header(rows)
        if not h:
            continue
        hi, sens, idx = h
        lines, tot = _lines(rows, hi, sens, idx, title)
        p = _infer_period(lines, title, rows, target)
        if p is None:
            continue
        per = found.setdefault(p, PeriodeTVA(p, *period_bounds(p)))
        per.onglets.append(title)
        (per.deductions if sens == "DED" else per.encaissements).extend(lines)
        if sens == "DED" and tot is not None:
            per.total_ded_imprime = tot
        elif sens == "ENC" and tot is not None:
            per.total_enc_imprime = tot
    if target and target in found:
        return [found[target]]
    if target:  # trimestre déclaré mois par mois, ou l'inverse
        tm = set(months_of(target))
        keep = [p for k, p in found.items() if set(months_of(k)) & tm]
        if keep:
            return keep
    if found:  # pas de période dans le nom : l'onglet le plus récent
        k = max(found, key=lambda x: period_bounds(x)[1])
        return [found[k]]
    return []


def _infer_period(lines: list[LigneTVA], title: str, rows, target: str | None) -> str | None:
    """Période réelle d'un onglet. Sous le régime de l'encaissement, c'est le mois (ou le trimestre) des règlements :
    les noms d'onglets et la ligne « PÉRIODE DU » sont souvent recopiés d'un mois sur l'autre sans être mis à jour."""
    from collections import Counter
    pr = _period_row(rows)
    if target:
        quarterly = "T" in target
    else:
        quarterly = bool(pr and (pr[1] - pr[0]).days > 40) or bool(re.search(r"\bT\s?[1-4]\b|TRIM", _norm(title).upper()))
    cnt = Counter()
    for l in lines:
        d = l.date_reglement
        if d and 2015 <= d.year <= 2099:
            cnt[f"{d.year}-T{(d.month - 1) // 3 + 1}" if quarterly else f"{d.year}-{d.month:02d}"] += 1
    if cnt:
        best, n = cnt.most_common(1)[0]
        if target and cnt.get(target, 0) * 2 >= sum(cnt.values()):
            return target
        return best
    p = _sheet_period(title) or (period_of(*pr) if pr else None) or target
    return p


def _lines(rows, hi: int, sens: str, idx: dict, title: str) -> tuple[list[LigneTVA], Decimal | None]:
    out, total = [], None
    for k, r in enumerate(rows[hi + 1:], start=hi + 2):
        get = lambda key: r[idx[key]] if key in idx and idx[key] < len(r) else None  # noqa: E731
        first = _norm(next((c for c in r if c not in (None, "")), ""))
        if first.startswith("total"):
            lab = " ".join(_norm(c) for c in r if isinstance(c, str))
            nums = [_dec(c) for c in r if isinstance(c, (int, float)) and not isinstance(c, bool)]
            nums = [n for n in nums if n is not None]
            if sens == "DED" and "tva deductible" in lab and nums:
                total = nums[0]
            elif sens == "ENC" and lab.strip() == "total" and len(nums) >= 3 and total is None:
                total = nums[2]
            continue
        tva, ttc, ht = _dec(get("tva")), _dec(get("ttc")), _dec(get("ht"))
        tiers, num = _txt(get("tiers")), _txt(get("numero"))
        if not tiers or (not tva and not ttc):
            continue
        taux = _dec(get("taux"))
        if taux is not None and taux <= 1:
            taux = (taux * 100).quantize(Decimal("0.01"))
        ln = LigneTVA(sens, num, _date(get("date_facture")), tiers, _txt(get("identifiant_fiscal")),
                      re.sub(r"\D", "", _txt(get("ice"))), _txt(get("nature")), ht or ZERO, taux, tva or ZERO,
                      ttc or ZERO, _txt(get("mode")), _date(get("date_reglement")), title, k)
        out.append(ln)
    return out, total


def summary(per: PeriodeTVA) -> dict:
    return {"periode": per.periode, "debut": per.debut.isoformat(), "fin": per.fin.isoformat(),
            "tva_deductible": str(q(sum((l.tva for l in per.deductions), ZERO))),
            "tva_exigible": str(q(sum((l.tva for l in per.encaissements), ZERO))),
            "nb_deductions": len(per.deductions), "nb_encaissements": len(per.encaissements),
            "total_ded_imprime": None if per.total_ded_imprime is None else str(per.total_ded_imprime),
            "total_enc_imprime": None if per.total_enc_imprime is None else str(per.total_enc_imprime),
            "credit_imprime": None if per.credit_imprime is None else str(per.credit_imprime),
            "onglets": per.onglets}


# ---------------------------------------------------------------- relevés PDF (« SOCIÉTÉ_T-DED_TVA 11.2026.pdf »)
_AMT = r"-?\d{1,3}(?:[ \u202f]\d{3})*[.,]\d{2}"
_D = r"\d{2}/\d{2}/\d{4}"
_RE_DED = re.compile(rf"^\s*(?P<num>\S.*?)\s+(?P<d1>{_D})\s+(?P<mid>.+?)\s+(?P<ht>{_AMT})\s+(?P<taux>\d+(?:[.,]\d+)?)\s?%\s+"
                     rf"(?P<tva>{_AMT})\s+(?P<ttc>{_AMT})\s+(?P<mode>.+?)\s+(?P<d2>{_D})\s*(?P<ice>\d+)?\s*$")
_RE_ENC = re.compile(rf"^\s*(?P<num>\S.*?)\s+(?P<d1>{_D})\s+(?P<mid>.+?)\s+(?P<ttc>{_AMT})\s+(?P<ht>{_AMT})\s+(?:\d{{1,4}}\s+)?"
                     rf"(?P<taux>\d+(?:[.,]\d+)?)\s?%\s+(?P<tva>{_AMT})\s+(?P<mode>.+?)\s+(?P<d2>{_D})\s*$")


def pdf_part(name: str) -> str:
    """« DED » ou « ENC » pour un relevé PDF qui ne couvre qu'un des deux côtés de la déclaration, sinon « »."""
    if Path(name).suffix.lower() != ".pdf":
        return ""
    n = _norm(Path(name).stem).upper()
    if re.search(r"\bDED\b|DEDUCTION|DECAISS", n):
        return "DED"
    if re.search(r"\bENC\b|ENCAISS", n):
        return "ENC"
    return ""


def _pdf_text(data: bytes) -> list[str]:
    """Texte des pages en conservant la mise en page (pdftotext -layout, à défaut pdfplumber)."""
    import shutil
    import subprocess
    import tempfile
    try:
        from app.ingestion.releve_ocr import _local_ocr
        _local_ocr()  # poppler embarqué sur le serveur (dossier .ocr)
    except Exception:  # noqa: BLE001
        pass
    if shutil.which("pdftotext"):
        with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
            f.write(data)
            f.flush()
            out = subprocess.run(["pdftotext", "-layout", f.name, "-"], capture_output=True, timeout=120).stdout
        return out.decode("utf-8", "replace").split("\f")
    import pdfplumber
    with pdfplumber.open(io.BytesIO(data)) as p:
        return [pg.extract_text(layout=True) or "" for pg in p.pages]


def _amt(s: str) -> Decimal:
    return Decimal(s.replace(" ", "").replace("\u202f", "").replace(",", ".")).quantize(Decimal("0.01"))


def parse_pdf(name: str, data: bytes) -> list[PeriodeTVA]:
    pages = _pdf_text(data)
    text = "\n".join(pages)
    low = _norm(text)
    if "releve des encaissements" in low:
        sens = "ENC"
    elif "ouvrant droit a deduction" in low or "droit a deduction" in low:
        sens = "DED"
    else:
        sens = pdf_part(name) or None
    if not sens:
        return []
    m = re.search(rf"P[EÉ]RIODE\s+DU\s+({_D})\s+AU\s+({_D})", text, re.I)
    if m:
        p = period_of(_date(m.group(1)), _date(m.group(2)))
    else:
        p = file_period(name)
    if not p:
        return []
    per = PeriodeTVA(p, *period_bounds(p))
    for pi, page in enumerate(pages, 1):
        per.onglets.append(f"PDF p.{pi}")
        for li, line in enumerate(page.splitlines(), 1):
            r = (_RE_DED if sens == "DED" else _RE_ENC).match(line)
            if not r:
                continue
            toks = r.group("mid").split()
            if sens == "DED":  # « FOURNISSEUR  IF  NATURE » : l'identifiant fiscal (chiffres seuls) sépare les deux libellés
                k = next((j for j in range(1, len(toks)) if re.fullmatch(r"\d{3,10}", toks[j])), None)
                tiers = " ".join(toks[:k]) if k else " ".join(toks)
                ifs = toks[k] if k else ""
                nature = " ".join(toks[k + 1:]) if k else ""
                ice = r.group("ice") or ""
            else:
                k = next((j for j in range(1, len(toks)) if re.fullmatch(r"\d{9,15}", toks[j])), None)
                tiers = " ".join(toks[:k]) if k else " ".join(toks)
                ice = toks[k] if k else ""
                ifs, nature = "", " ".join(toks[k + 1:]) if k else ""
            taux = Decimal(r.group("taux").replace(",", "."))
            tva = _amt(r.group("tva"))
            if tva == 0 and _amt(r.group("ttc")) == 0:
                continue  # ligne modèle vide
            ln = LigneTVA(sens, r.group("num").strip(), _date(r.group("d1")), tiers, ifs, ice, nature,
                          _amt(r.group("ht")), taux, tva, _amt(r.group("ttc")), r.group("mode").strip(), _date(r.group("d2")),
                          f"PDF p.{pi}", li)
            (per.deductions if sens == "DED" else per.encaissements).append(ln)
    if sens == "DED":
        t = re.search(rf"TOTAL\s+TVA\s+D[EÉ]DUCTIBLE\s+({_AMT})", text, re.I)
        per.total_ded_imprime = _amt(t.group(1)) if t else None
        c = re.search(rf"Cr[ée]dit\s+[àa]\s+reporter\s+\d+\s+({_AMT})", text, re.I)
        per.credit_imprime = _amt(c.group(1)) if c else None
    else:
        t = None
        for line in text.splitlines():
            if re.match(r"^\s*TOTAL\s", line) and len(re.findall(_AMT, line)) >= 3:
                t = re.findall(_AMT, line)[-1]
        per.total_enc_imprime = _amt(t) if t else None
    if not per.deductions and not per.encaissements:
        return []
    return [per]
