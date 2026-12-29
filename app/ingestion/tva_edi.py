"""Déclarations de TVA déposées à la DGI par EDI (SIMPL-TVA).

Formats acceptés :
- XML du relevé des déductions (« DeclarationReleveDeduction » : identifiantFiscal, annee, periode, regime, rd…) ;
- PDF de la déclaration ou de l'accusé de dépôt SIMPL (texte) : totaux TVA exigible, TVA déductible, crédit antérieur,
  TVA due ou crédit ;
- Excel / CSV récapitulatif (une ligne par période : période, TVA exigible, TVA déductible, crédit antérieur, TVA due,
  crédit).
Chaque format produit des périodes {periode, tva_exigible, tva_deductible, credit_anterieur, tva_due, credit, lignes}.
"""
from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation
from pathlib import Path

from app.ingestion.tva_equipe import _date, _norm, file_period

MODES = {"1": "ESPECES", "2": "CHEQUE", "3": "PRELEVEMENT", "4": "VIREMENT", "5": "EFFET", "6": "COMPENSATION", "7": "AUTRES"}


def _dec(s) -> Decimal | None:
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return Decimal(repr(float(s))).quantize(Decimal("0.01"))
    t = str(s).replace("\xa0", "").replace(" ", "")
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+,\d{1,2}", t):
        t = t.replace(".", "")
    t = t.replace(",", ".")
    try:
        return Decimal(t).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _find(el, *names):
    for c in el.iter():
        if _local(c.tag) in names:
            return c
    return None


def _txt(el, *names) -> str:
    c = _find(el, *names)
    return (c.text or "").strip() if c is not None and c.text else ""


def parse_xml(data: bytes) -> dict:
    root = ET.fromstring(data)
    annee = _txt(root, "annee")
    per = _txt(root, "periode")
    regime = _txt(root, "regime")
    if not (annee and per):
        raise ValueError("XML EDI : année ou période absente")
    periode = f"{int(annee)}-T{int(per)}" if regime == "2" else f"{int(annee)}-{int(per):02d}"
    lignes = []
    for rd in root.iter():
        if _local(rd.tag) != "rd":
            continue
        mp = _txt(rd, "id")
        lignes.append({
            "sens": "DED", "numero": _txt(rd, "num"), "date_facture": (_date(_txt(rd, "dfac")) or "") and str(_date(_txt(rd, "dfac"))),
            "tiers": _txt(rd, "nom"), "identifiant_fiscal": _txt(rd, "if"), "ice": re.sub(r"\D", "", _txt(rd, "ice")),
            "nature": _txt(rd, "des"), "ht": str(_dec(_txt(rd, "mht")) or 0), "taux": str(_dec(_txt(rd, "tx")) or ""),
            "tva": str(_dec(_txt(rd, "tva")) or 0), "ttc": str(_dec(_txt(rd, "ttc")) or 0), "mode": MODES.get(mp, mp),
            "date_reglement": (_date(_txt(rd, "dpai")) or "") and str(_date(_txt(rd, "dpai"))), "onglet": "XML", "ligne": len(lignes) + 1})
    ded = sum((Decimal(l["tva"]) for l in lignes), Decimal(0))
    return {"periode": periode, "identifiant_fiscal": _txt(root, "identifiantfiscal"), "lignes": lignes,
            "tva_deductible_releve": str(ded)}


LABELS = {
    "tva_exigible": (r"total\s+(?:de\s+la\s+)?t\.?v\.?a\.?\s+(?:exigible|due\s+brute|collect[ée]e)", r"tva\s+exigible"),
    "tva_deductible": (r"total\s+(?:de\s+la\s+)?t\.?v\.?a\.?\s+(?:d[ée]ductible|r[ée]cup[ée]rable)", r"tva\s+d[ée]ductible"),
    "credit_anterieur": (r"cr[ée]dit\s+(?:de\s+tva\s+)?(?:ant[ée]rieur|report[ée]|du\s+mois\s+pr[ée]c[ée]dent)",),
    "tva_due": (r"(?:montant\s+de\s+la\s+)?t\.?v\.?a\.?\s+due(?!\s+brute)", r"montant\s+[àa]\s+payer", r"net\s+[àa]\s+payer"),
    "credit": (r"cr[ée]dit\s+(?:de\s+tva\s+)?(?:[àa]\s+reporter|du\s+mois|de\s+la\s+p[ée]riode)", r"cr[ée]dit\s+de\s+tva(?!\s+ant)"),
}
AMT = r"(-?\d{1,3}(?:[\s. ]\d{3})*(?:,\d{1,2})?|-?\d+(?:[.,]\d{1,2})?)"


def parse_pdf_text(text: str, name: str) -> dict:
    t = re.sub(r"[ \t]+", " ", text)
    out = {}
    for key, pats in LABELS.items():
        for pat in pats:
            m = re.search(pat + r"[^\d\n-]{0,60}" + AMT, t, re.I)
            if m:
                out[key] = str(_dec(m.group(1)))
                break
    periode = None
    m = re.search(r"p[ée]riode\s*:?\s*(?:du\s*)?(\d{2}/\d{2}/\d{4})\s*(?:au|-)\s*(\d{2}/\d{2}/\d{4})", t, re.I)
    if m:
        from app.ingestion.tva_equipe import period_of
        periode = period_of(_date(m.group(1)), _date(m.group(2)))
    periode = periode or file_period(name)
    if not periode or not out:
        raise ValueError("PDF EDI : période ou montants non trouvés — déposez le XML ou le récapitulatif Excel")
    return {"periode": periode, **out, "lignes": []}


def parse_table(name: str, data: bytes) -> list[dict]:
    from app.ingestion.readers import read_rows
    rows, _, _ = read_rows(name, data)
    hdr = None
    for i, r in enumerate(rows[:20]):
        cells = [_norm(c) for c in r]
        if any(c.startswith(("periode", "mois")) for c in cells) and any("tva" in c for c in cells):
            hdr = (i, cells)
            break
    if not hdr:
        raise ValueError("Récapitulatif EDI : colonnes « Période » et montants de TVA introuvables")
    i, cells = hdr
    col = {}
    for j, c in enumerate(cells):
        if c.startswith(("periode", "mois")):
            col["periode"] = j
        elif "exigible" in c or "collecte" in c:
            col["tva_exigible"] = j
        elif "deductible" in c or "recuperable" in c:
            col["tva_deductible"] = j
        elif "credit" in c and ("anterieur" in c or "report" in c or "precedent" in c):
            col["credit_anterieur"] = j
        elif "due" in c or "payer" in c:
            col["tva_due"] = j
        elif "credit" in c:
            col["credit"] = j
    out = []
    for r in rows[i + 1:]:
        if col.get("periode") is None or col["periode"] >= len(r) or not str(r[col["periode"]]).strip():
            continue
        raw = str(r[col["periode"]]).strip()
        d = _date(raw)
        p = file_period(raw + " x") or (d and f"{d.year}-{d.month:02d}")
        if not p:
            continue
        out.append({"periode": p, **{k: str(_dec(r[j])) for k, j in col.items() if k != "periode" and j < len(r) and _dec(r[j]) is not None},
                    "lignes": []})
    return out


def parse(name: str, data: bytes) -> list[dict]:
    suf = Path(name).suffix.lower()
    if suf == ".xml":
        return [parse_xml(data)]
    if suf == ".pdf":
        import pdfplumber
        with pdfplumber.open(io.BytesIO(data)) as p:
            text = "\n".join(pg.extract_text() or "" for pg in p.pages)
        return [parse_pdf_text(text, name)]
    return parse_table(name, data)
