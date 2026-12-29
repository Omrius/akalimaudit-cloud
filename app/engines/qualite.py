"""Qualité comptable : numérotation continue des factures de vente, compte habituel par tiers, importations."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from decimal import Decimal

from app.core.config import starts
from app.core.money import ZERO, q
from app.engines.pieces import Piece

INV_RE = re.compile(r"\b([A-Z]{1,4})[-_ ]?((?:19|20)\d{2})[/-](\d{2,6})\b")


def invoice_sequences(pieces: list[Piece], rules: dict) -> dict:
    """Factures de vente : trous et doublons dans chaque série (préfixe + année), ex. FA-2026/0025."""
    seen = defaultdict(dict)  # série -> numéro -> pièces
    for p in pieces:
        if p.kind != "vente":
            continue
        m = INV_RE.search(p.libelle.upper())
        if not m:
            continue
        serie, num = f"{m.group(1)}-{m.group(2)}", int(m.group(3))
        seen[serie].setdefault(num, []).append(p)
    series, anomalies = [], []
    for serie, nums in sorted(seen.items()):
        ks = sorted(nums)
        holes = [n for n in range(ks[0], ks[-1] + 1) if n not in nums]
        dups = {n: ps for n, ps in nums.items() if len({x.date for x in ps}) > 1 or len(ps) > 1 and len({x.libelle for x in ps}) > 1}
        series.append({"serie": serie, "premier": ks[0], "dernier": ks[-1], "nb": len(ks), "trous": holes, "doublons": sorted(dups)})
        if holes:
            anomalies.append({"code": "QUAL_NUMEROTATION_TROU", "categorie": "Qualité GL", "criticite": "Moyenne",
                              "message": f"Factures de vente {serie} : {len(holes)} numéro(s) absent(s) du Grand Livre entre {ks[0]} et {ks[-1]} ({', '.join(str(h) for h in holes[:15])}{'…' if len(holes) > 15 else ''})",
                              "fingerprint": f"NUMTROU|{serie}", "details": {"serie": serie, "trous": holes}})
        for n, ps in dups.items():
            anomalies.append({"code": "QUAL_NUMEROTATION_DOUBLON", "categorie": "Qualité GL", "criticite": "Moyenne",
                              "message": f"Facture {serie}/{n} utilisée par {len(ps)} pièces différentes ({', '.join(f'{x.journal} {x.piece} du {x.date:%d/%m/%Y}' for x in ps)})",
                              "fingerprint": f"NUMDBL|{serie}|{n}", "details": {"serie": serie, "numero": n}})
    return {"series": series, "anomalies": anomalies}


def usual_accounts(pieces: list[Piece], rules: dict) -> dict:
    """Compte de charge (fournisseur) ou de produit (client) habituel : alerte quand une facture s'en écarte."""
    H = rules.get("tiers_habitudes", {})
    nmin, share = int(H.get("min_factures", 3)), float(H.get("part_min", 0.7))
    L = rules["loi_69_21"]
    hist = defaultdict(list)
    for p in pieces:
        if p.kind not in ("achat", "vente"):
            continue
        tp = L["prefixes_fournisseurs"] if p.kind == "achat" else L["prefixes_clients"]
        bp = ["61", "2"] if p.kind == "achat" else ["71"]
        tiers = next((l.account for l in p.lines if starts(l.account, tp)), None)
        if not tiers or tiers.endswith("0000"):
            continue
        main = max((l for l in p.lines if starts(l.account, bp)), key=lambda l: l.debit + l.credit, default=None)
        if main:
            hist[tiers].append((main.account, p))
    out, anomalies = [], []
    for tiers, items in hist.items():
        cnt = Counter(a for a, _ in items)
        acc, n = cnt.most_common(1)[0]
        if len(items) < nmin or n / len(items) < share:
            continue
        out.append({"tiers": tiers, "compte_habituel": acc, "factures": len(items), "part": round(n / len(items) * 100)})
        for a, p in items:
            if a != acc and not (a[:4] == acc[:4]):
                anomalies.append({"code": "QUAL_COMPTE_INHABITUEL", "categorie": "Qualité GL", "criticite": "Faible",
                                  "message": f"« {p.libelle} » imputé en {a} alors que {tiers} est habituellement passé en {acc} ({n}/{len(items)} factures)",
                                  "fingerprint": f"CPTINH|{p.key}", "details": {**p.ref(), "compte": a, "compte_habituel": acc, "tiers": tiers}})
    return {"habitudes": out, "anomalies": anomalies}


def imports(pieces: list[Piece], rules: dict) -> dict:
    """Importations, regroupées par journal et date de DUM (les exports Sage numérotent souvent chaque ligne
    d'un dossier d'import séparément). La TVA payée en douane doit être isolée sur son compte (34552800 par
    défaut) et un dossier d'import comporte normalement de la TVA (douane et/ou frais d'approche)."""
    T = rules["tva"]
    imp_j = set(T.get("journaux_import_sans_controle_taux", []))
    douane_acc = T.get("comptes_tva_douane", ["345528"])
    kw = [k.upper() for k in T.get("mots_cles_douane", ["DOUANE", "DUM", "ADII"])]
    seuil = Decimal(str(T.get("seuil_alerte_charge_sans_tva_dh", 500)))
    groups = defaultdict(list)
    for p in pieces:
        if p.journal in imp_j:
            groups[(p.journal, p.date)].append(p)
    rows, anomalies = [], []
    for (j, d), ps in sorted(groups.items(), key=lambda x: x[0][1]):
        lines = [l for p in ps for l in p.lines]
        tot = lambda pref, excl=(): sum((l.debit - l.credit for l in lines if starts(l.account, pref) and not starts(l.account, excl)), ZERO)
        tva_d, tva_o, cost = tot(douane_acc), tot(T["comptes"]["tva_recuperable_tous"], douane_acc), tot(["61", "2"])
        customs = any(any(k in l.libelle.upper() for k in kw) for l in lines)
        ref = {"journal": j, "date": d.isoformat(), "pieces": sorted({p.piece for p in ps}), "lignes": [l.line_no for l in lines][:40]}
        rows.append({**ref, "tva_douane": str(q(tva_d)), "tva_autres": str(q(tva_o)), "cout": str(q(cost)), "douane": customs})
        if customs and tva_d == 0 and tva_o > 0:
            anomalies.append({"code": "TVA_IMPORT_COMPTE", "categorie": "TVA", "criticite": "Faible",
                              "message": f"Import du {d:%d/%m/%Y} ({j}) : opération de douane sans TVA sur {douane_acc[0]} ({q(tva_o)} DH de TVA sur d'autres comptes 3455)",
                              "fingerprint": f"IMPCPT|{j}|{d}", "details": ref})
        if cost >= seuil and tva_d == 0 and tva_o == 0:
            anomalies.append({"code": "TVA_IMPORT_SANS_TVA", "categorie": "TVA", "criticite": "Moyenne",
                              "message": f"Import du {d:%d/%m/%Y} ({j}) : {q(cost)} DH d'achats importés sans TVA de douane ni de frais d'approche à cette date",
                              "fingerprint": f"IMPSANS|{j}|{d}", "details": ref})
    return {"rows": rows, "anomalies": anomalies}


def extra_decimals(raw) -> bool:
    """Montant saisi avec plus de 2 décimales (ex. 23 089,229) : refusé à l'import Sage, source d'écarts d'arrondi."""
    if raw is None or isinstance(raw, bool):
        return False
    if isinstance(raw, (int,)):
        return False
    if isinstance(raw, float):
        return abs(raw * 100 - round(raw * 100)) > 1e-6
    s = str(raw).strip().replace(" ", "").replace(" ", "")
    m = re.search(r"[.,](\d+)\s*-?$", s)
    return bool(m and len(m.group(1)) > 2 and not (s.count(".") + s.count(",") > 1 and len(m.group(1)) == 3))


_ = (Decimal, ZERO)
