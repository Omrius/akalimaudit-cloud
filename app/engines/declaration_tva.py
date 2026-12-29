"""Reconstitution de la déclaration de TVA mensuelle — régime de l'encaissement (art. 95 et 101 CGI).

TVA exigible du mois M   = Σ encaissements clients du mois M × (TVA / TTC de la facture encaissée)
TVA déductible du mois M = Σ paiements fournisseurs du mois M × (TVA / TTC de la facture payée)
                           + TVA à l'importation (DUM) du mois M
Résultat = exigible − déductible − crédit reporté du mois précédent  ( > 0 : TVA due ; < 0 : crédit).
Les montants sont comparés à ce qui est comptabilisé (OD de TVA : 4456 / 3456) et, si saisi, à ce qui a été déclaré.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from decimal import Decimal

from app.core.config import starts
from app.core.dates import month_key
from app.core.money import ZERO, q
from app.engines.pieces import Piece
from app.engines.tresorerie import _mlab, _months
from app.ingestion.models import Entry


def reconstitute(rows_clients: list[dict], rows_fourn: list[dict], pieces: list[Piece], entries: list[Entry], rules: dict,
                 start: date, end: date, declared: dict | None = None) -> dict:
    T = rules["tva"]
    c = T["comptes"]
    tol = Decimal(str(T.get("tolerance_declaration_dh", 50)))
    line_piece = {l.line_no: p for p in pieces for l in p.lines}
    bank_journals = {l.journal for p in pieces if p.kind == "reglement" for l in p.lines}
    bank_journals |= {j for j in ("CAI", "CAIS", "CA") if j}
    ex = defaultdict(lambda: ZERO)
    de = defaultdict(lambda: ZERO)
    unknown = {"clients": ZERO, "fournisseurs": ZERO}

    dflt = T.get("taux_defaut_reports_pct")  # factures reprises en à-nouveau : TVA inconnue dans le GL de l'exercice
    dflt_ratio = Decimal(str(dflt)) / (100 + Decimal(str(dflt))) if dflt is not None else None
    estimated = {"clients": ZERO, "fournisseurs": ZERO}

    def ratio(row, kind):
        p = line_piece.get(row["ligne"])
        ttc = Decimal(row["ttc"])
        if p and p.kind == "an" and dflt_ratio is not None:
            return ("defaut", dflt_ratio)
        if not p or p.kind != kind or ttc == 0:
            return None
        tva = -p.sum(c["tva_facturee"]) if kind == "vente" else p.sum(c["tva_recuperable_tous"])
        return ("facture", tva / ttc)

    for rows, kind, bucket, side in ((rows_clients, "vente", ex, "clients"), (rows_fourn, "achat", de, "fournisseurs")):
        for r in rows:
            rt = ratio(r, kind)
            for g in r["reglements"]:
                d = date.fromisoformat(g["date"])
                if not (start <= d <= end) or (g.get("journal") and g["journal"] not in bank_journals and not g["journal"].startswith(("BQ", "EFF", "FEAP", "CEAR"))):
                    continue
                if rt is None:
                    unknown[side] += Decimal(g["montant"])
                    continue
                if rt[0] == "defaut":
                    estimated[side] += Decimal(g["montant"])
                bucket[month_key(d)] += Decimal(g["montant"]) * rt[1]
    # TVA à l'importation : déductible au paiement de la DUM (approchée par la date de la pièce d'import)
    imp_j = set(T.get("journaux_import_sans_controle_taux", []))
    imp = defaultdict(lambda: ZERO)
    for p in pieces:
        if p.journal in imp_j and start <= p.date <= end:
            v = p.sum(c["tva_recuperable_tous"])
            if v > 0:
                imp[month_key(p.date)] += v
                de[month_key(p.date)] += v
    # Comptabilisé : TVA due (4456 crédit) et crédit de TVA constitué (3456 débit) par mois
    due_b, cred_b = defaultdict(lambda: ZERO), defaultdict(lambda: ZERO)
    for e in entries:
        if not (start <= e.date <= end):
            continue
        if starts(e.account, c["tva_due"]):
            due_b[month_key(e.date)] += e.credit - e.debit
        elif starts(e.account, c["credit_tva"]) and e.journal not in ("RAN", "AN"):
            cred_b[month_key(e.date)] += e.debit
    opening_credit = sum((e.debit - e.credit for e in entries if starts(e.account, c["credit_tva"]) and (e.date < start or e.journal in ("RAN", "AN"))), ZERO)
    carry = max(opening_credit, ZERO)
    out, anomalies = [], []
    declared = declared or {}
    for mk in _months(start, end):
        net = ex[mk] - de[mk] - carry
        due_t, credit_t = (net, ZERO) if net > 0 else (ZERO, -net)
        booked_due, booked_credit = due_b[mk], cred_b[mk]
        d = declared.get(mk) or {}
        row = {"mois": mk, "libelle": _mlab(mk), "tva_exigible": str(q(ex[mk])), "tva_deductible": str(q(de[mk])),
               "dont_import": str(q(imp[mk])), "credit_reporte": str(q(carry)),
               "tva_due_theorique": str(q(due_t)), "credit_theorique": str(q(credit_t)),
               "tva_due_comptabilisee": str(q(booked_due)), "credit_comptabilise": str(q(booked_credit)),
               "tva_due_declaree": d.get("tva_due"), "credit_declare": d.get("credit")}
        has_book = booked_due != 0 or booked_credit != 0
        gap = (due_t - booked_due) - (credit_t - booked_credit)
        row["ecart_comptabilise"] = str(q(gap)) if has_book else None
        if d:
            dgap = (due_t - Decimal(str(d.get("tva_due") or 0))) - (credit_t - Decimal(str(d.get("credit") or 0)))
            row["ecart_declare"] = str(q(dgap))
            if abs(dgap) > tol:
                anomalies.append({"code": "TVA_DECL_ECART_DECLARE", "categorie": "TVA", "criticite": "Élevée",
                                  "message": f"{_mlab(mk)} : la déclaration déposée s'écarte de {q(dgap)} DH de la TVA reconstituée à partir des encaissements et paiements",
                                  "fingerprint": f"TVADECL|{mk}", "details": {"mois": mk, "ecart": str(q(dgap))}})
        else:
            row["ecart_declare"] = None
        if has_book and abs(gap) > max(tol, Decimal("0.05") * max(due_t + credit_t, booked_due + booked_credit)):
            anomalies.append({"code": "TVA_DECL_ECART_COMPTA", "categorie": "TVA", "criticite": "Moyenne",
                              "message": f"{_mlab(mk)} : TVA {'due' if due_t else 'crédit'} reconstituée {q(due_t or credit_t)} DH ; comptabilisée {q(booked_due or booked_credit)} DH (écart {q(gap)} DH)",
                              "fingerprint": f"TVACOMPTA|{mk}", "details": {"mois": mk, "ecart": str(q(gap))}})
        carry = credit_t if not has_book else booked_credit if booked_credit else ZERO
        out.append(row)
    return {"mois": out, "anomalies": anomalies,
            "non_reconstituable": {k: str(q(v)) for k, v in unknown.items()},
            "estime_taux_defaut": {k: str(q(v)) for k, v in estimated.items()}, "taux_defaut_reports_pct": dflt,
            "credit_ouverture": str(q(opening_credit))}
