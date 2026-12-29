"""Situation provisoire approximative : CPC simplifié PCG Maroc, trésorerie glissante, score de complétude."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from app.core.config import starts
from app.core.dates import end_of_month, parse_date
from app.core.money import ZERO, q
from app.engines.pieces import AN_JOURNALS
from app.ingestion.models import Entry

HUNDRED = Decimal("100")


def cpc(entries: list[Entry], rules: dict, start: date, end: date, estimations: list[dict] | None = None,
        include_estimations: bool = True) -> dict:
    rubs = rules["cpc"]["rubriques"]
    gl_amt = defaultdict(lambda: ZERO)
    by_acc = defaultdict(lambda: ZERO)
    for e in entries:
        if not (start <= e.date <= end) or e.journal in AN_JOURNALS or e.account[0] not in "67":
            continue
        by_acc[e.account] += e.debit - e.credit
    est_acc = defaultdict(lambda: ZERO)
    est_used = []
    for es in (estimations or []):
        if es.get("statut", "Active") != "Active":
            continue
        d = parse_date(es.get("date")) or end
        exp = parse_date(es.get("expiration"))
        if not (start <= d <= end) or (exp and exp < end):
            continue
        sign = Decimal(1) if es["compte"].startswith("6") else Decimal(-1)
        est_acc[es["compte"]] += sign * Decimal(str(es["montant"]))
        est_used.append(es)

    def rub_total(r, source):
        src = by_acc if source == "gl" else est_acc
        tot = sum((v for a, v in src.items() if starts(a, r["prefixes"])), ZERO)
        return tot if r["sens"] == "charge" else -tot

    lines = []
    totals = {}
    for r in rubs:
        g = rub_total(r, "gl")
        es = rub_total(r, "est") if include_estimations else ZERO
        totals[r["code"]] = g + es
        detail = []
        for d in r.get("detail", []):
            dg = sum((v for a, v in by_acc.items() if starts(a, d["prefixes"])), ZERO)
            de = sum((v for a, v in est_acc.items() if starts(a, d["prefixes"])), ZERO) if include_estimations else ZERO
            if dg or de:
                detail.append({"libelle": d["libelle"], "grand_livre": str(q(dg)), "estimation": str(q(de)), "total": str(q(dg + de))})
        lines.append({"code": r["code"], "libelle": r["libelle"], "grand_livre": str(q(g)), "estimation": str(q(es)),
                      "total": str(q(g + es)), "detail": detail})
    T = lambda k: totals.get(k, ZERO)
    re_ = T("PE") - T("CE")
    rf = T("PF") - T("CF")
    rc = re_ + rf
    rnc = T("PNC") - T("CNC")
    rai = rc + rnc
    ca = sum((-v for a, v in by_acc.items() if a.startswith("71")), ZERO)
    is_cfg = rules["cpc"].get("is_indicatif", {})
    is_est = ZERO
    if is_cfg.get("actif") and T("IS") == ZERO:
        cm = q(ca * Decimal(str(is_cfg["cotisation_minimale_pct"])) / HUNDRED)
        is_est = max(q(max(rai, ZERO) * Decimal(str(is_cfg["taux_pct"])) / HUNDRED), cm)
    gl_only = None
    if include_estimations and est_used:
        gl_only = cpc(entries, rules, start, end, estimations, include_estimations=False)["resultats"]
    part_est = sum((Decimal(str(e["montant"])) for e in est_used), ZERO)
    return {
        "periode": {"debut": start.isoformat(), "fin": end.isoformat()},
        "rubriques": lines,
        "resultats": {
            "resultat_exploitation": str(q(re_)), "resultat_financier": str(q(rf)),
            "resultat_courant": str(q(rc)), "resultat_non_courant": str(q(rnc)),
            "resultat_avant_impot": str(q(rai)), "is_comptabilise": str(q(T("IS"))),
            "is_indicatif": str(is_est), "resultat_net_approx": str(q(rai - T("IS") - is_est)),
            "chiffre_affaires": str(q(ca)),
        },
        "resultats_gl_seul": gl_only,
        "estimations_incluses": len(est_used) if include_estimations else 0,
        "poids_estimations": str(q(part_est)),
    }


def treasury(start_balance: Decimal, start_source: str, ref: date, open_clients: list[dict], open_suppliers: list[dict],
             estimations: list[dict], rules: dict) -> dict:
    cfg = rules["tresorerie"]
    horizons = [(f"{h} jours", ref + timedelta(days=h)) for h in cfg["horizons_jours"]]
    if cfg.get("inclure_fin_de_mois"):
        eom = end_of_month(ref)
        if eom == ref:  # date de référence déjà en fin de mois : fin du mois suivant
            eom = end_of_month(ref + timedelta(days=1))
        horizons.append(("Fin de mois", eom))
    horizons.sort(key=lambda x: x[1])
    include_overdue = cfg.get("inclure_echus_dans_premier_horizon", True)

    def flows(items, until):
        tot = ZERO
        for it in items:
            due = parse_date(it["echeance"])
            rem = Decimal(it["reste"])
            if rem <= 0:
                continue
            if due <= until and (due > ref or include_overdue):
                tot += rem
        return tot

    def est_out(until):
        tot = ZERO
        for e in estimations or []:
            d = parse_date(e.get("date"))
            if e.get("statut", "Active") == "Active" and d and ref < d <= until and e["compte"].startswith("6"):
                tot += Decimal(str(e["montant"]))
        return tot

    rows = []
    for label, until in horizons:
        inn, out, est = flows(open_clients, until), flows(open_suppliers, until), est_out(until)
        rows.append({"horizon": label, "date": until.isoformat(), "solde_depart": str(q(start_balance)),
                     "encaissements_attendus": str(q(inn)), "decaissements_prevus": str(q(out)),
                     "estimations": str(q(est)), "solde_projete": str(q(start_balance + inn - out - est))})
    overdue_in = sum((Decimal(i["reste"]) for i in open_clients if parse_date(i["echeance"]) <= ref and Decimal(i["reste"]) > 0), ZERO)
    overdue_out = sum((Decimal(i["reste"]) for i in open_suppliers if parse_date(i["echeance"]) <= ref and Decimal(i["reste"]) > 0), ZERO)
    return {"date_reference": ref.isoformat(), "solde_depart": str(q(start_balance)), "source_solde": start_source,
            "horizons": rows, "creances_echues": str(q(overdue_in)), "dettes_echues": str(q(overdue_out))}


def completeness(rules: dict, recon_rate: float | None, days_since_import: int | None, lettrage_ratio: float | None,
                 est_weight: float | None) -> dict:
    cfg = rules["completude"]
    w = cfg["poids"]
    comp = {
        "rapprochement": (recon_rate or 0) / 100 if recon_rate is not None else 0.0,
        "fraicheur": max(0.0, 1 - (days_since_import or 0) / cfg["fraicheur_jours_max"]) if days_since_import is not None else 0.0,
        "lettrage": lettrage_ratio if lettrage_ratio is not None else 0.0,
        "estimations": max(0.0, 1 - (est_weight or 0)),
    }
    total_w = sum(w.values())
    score = round(sum(comp[k] * w[k] for k in w) / total_w * 100, 1)
    badge = next(s["badge"] for s in sorted(cfg["seuils_badge"], key=lambda s: -s["min"]) if score >= s["min"])
    notes = []
    if recon_rate is None:
        notes.append("Aucun relevé bancaire importé : composante rapprochement à 0.")
    return {"score": score, "badge": badge, "composantes": {k: round(v * 100, 1) for k, v in comp.items()},
            "poids": w, "notes": notes}


def lettrage_ratio(entries: list[Entry], rules: dict, ref: date) -> float | None:
    pref = rules["loi_69_21"]["prefixes_fournisseurs"] + rules["loi_69_21"]["prefixes_clients"]
    tiers = [e for e in entries if starts(e.account, pref) and e.date <= ref]
    if not tiers:
        return None
    tot = sum((e.debit + e.credit for e in tiers), ZERO)
    lett = sum((e.debit + e.credit for e in tiers if e.lettrage), ZERO)
    return float(lett / tot) if tot else None
