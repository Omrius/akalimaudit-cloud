"""Échéanciers clients et fournisseurs : antériorité, calendrier, par tiers, rappels. Déterministe."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from app.core.dates import parse_date
from app.core.money import ZERO, q

BUCKETS = [  # (libellé, jours min inclus, jours max inclus) — jours = date de référence - échéance
    ("Échu > 90 j", 91, None), ("Échu 61–90 j", 61, 90), ("Échu 31–60 j", 31, 60), ("Échu 1–30 j", 1, 30),
    ("À échoir ≤ 7 j", -7, 0), ("À échoir 8–30 j", -30, -8), ("À échoir > 30 j", None, -31),
]


def _bucket(days: int) -> str:
    for label, lo, hi in BUCKETS:
        if (lo is None or days >= lo) and (hi is None or days <= hi):
            return label
    return BUCKETS[-1][0]


def build(rows: list[dict], ref: date, rules: dict, side: str, relances: list[dict] | None = None) -> dict:
    """rows : lignes du moteur Loi 69-21 (une par facture). relances : historique des relances enregistrées."""
    cfg = rules.get("echeancier", {})
    rappel_avant = int(cfg.get("rappel_jours_avant_echeance", 7))
    delai_relance = int(cfg.get("delai_entre_relances_jours", 15))
    last_rel = {}
    for r in relances or []:
        k = (r["compte"], r.get("ligne"))
        d = parse_date(r["date"])
        if k not in last_rel or d > last_rel[k][0]:
            last_rel[k] = (d, r)
        kt = (r["compte"], None)
        if kt not in last_rel or d > last_rel[kt][0]:
            last_rel[kt] = (d, r)

    items = []
    for r in rows:
        rem = Decimal(r["reste"])
        if rem <= 0:
            continue
        due = parse_date(r["echeance"])
        days = (ref - due).days
        lr = last_rel.get((r["compte"], r["ligne"])) or last_rel.get((r["compte"], None))
        last = lr[0] if lr else None
        need = (days > 0 or -days <= rappel_avant) and (last is None or (ref - last).days >= delai_relance)
        if days > 0:
            niveau = 3 if days > 60 else 2 if days > 30 else 1
        else:
            niveau = 0
        items.append({
            "compte": r["compte"], "tiers": r["tiers"] or r["compte"], "ligne": r["ligne"], "libelle": r["libelle"],
            "date_facture": r["date_facture"], "echeance": r["echeance"], "ttc": r["ttc"], "reste": str(rem),
            "jours": days, "tranche": _bucket(days), "niveau_relance": niveau,
            "derniere_relance": last.isoformat() if last else None, "rappel_du": need,
            "amende_estimee": r.get("amende_estimee_ouverte", "0.00"), "base_echeance": r.get("base_echeance", ""),
        })
    items.sort(key=lambda i: (i["echeance"], i["compte"]))

    buckets = []
    for label, _, _ in BUCKETS:
        sel = [i for i in items if i["tranche"] == label]
        buckets.append({"tranche": label, "nb": len(sel), "montant": str(q(sum((Decimal(i["reste"]) for i in sel), ZERO))),
                        "echu": label.startswith("Échu")})

    # calendrier : 12 semaines glissantes (lundi), l'échu est regroupé dans « En retard »
    monday = ref - timedelta(days=ref.weekday())
    weeks = []
    for w in range(12):
        start = monday + timedelta(weeks=w)
        end = start + timedelta(days=6)
        sel = [i for i in items if start <= parse_date(i["echeance"]) <= end and parse_date(i["echeance"]) >= ref]
        weeks.append({"semaine": start.isoformat(), "fin": end.isoformat(), "nb": len(sel),
                      "montant": str(q(sum((Decimal(i["reste"]) for i in sel), ZERO)))})

    by_t = defaultdict(lambda: {"nb": 0, "reste": ZERO, "echu": ZERO, "plus_ancienne": None, "a_relancer": 0, "amende": ZERO})
    for i in items:
        t = by_t[(i["compte"], i["tiers"])]
        t["nb"] += 1
        t["reste"] += Decimal(i["reste"])
        if i["jours"] > 0:
            t["echu"] += Decimal(i["reste"])
        t["amende"] += Decimal(i["amende_estimee"] or "0")
        if t["plus_ancienne"] is None or i["echeance"] < t["plus_ancienne"]:
            t["plus_ancienne"] = i["echeance"]
        t["a_relancer"] += 1 if i["rappel_du"] else 0
    tiers = sorted(({"compte": k[0], "tiers": k[1], "nb": v["nb"], "reste": str(q(v["reste"])), "echu": str(q(v["echu"])),
                     "plus_ancienne_echeance": v["plus_ancienne"], "jours_max": (ref - parse_date(v["plus_ancienne"])).days,
                     "a_relancer": v["a_relancer"], "amende_estimee": str(q(v["amende"])),
                     "derniere_relance": (last_rel.get((k[0], None)) or [None])[0] and last_rel[(k[0], None)][0].isoformat()}
                    for k, v in by_t.items()), key=lambda t: -Decimal(t["echu"]) or -Decimal(t["reste"]))
    tiers.sort(key=lambda t: (-Decimal(t["echu"]), -Decimal(t["reste"])))

    tot = q(sum((Decimal(i["reste"]) for i in items), ZERO))
    echu = q(sum((Decimal(i["reste"]) for i in items if i["jours"] > 0), ZERO))
    a7 = q(sum((Decimal(i["reste"]) for i in items if -7 <= i["jours"] <= 0), ZERO))
    a30 = q(sum((Decimal(i["reste"]) for i in items if -30 <= i["jours"] <= 0), ZERO))
    # délai moyen pondéré d'ancienneté du retard
    w = sum((Decimal(i["reste"]) * i["jours"] for i in items if i["jours"] > 0), ZERO)
    return {
        "side": side, "date_reference": ref.isoformat(),
        "resume": {"encours": str(tot), "echu": str(echu), "a_echoir_7j": str(a7), "a_echoir_30j": str(a30),
                   "nb_factures": len(items), "nb_rappels": sum(1 for i in items if i["rappel_du"]),
                   "retard_moyen_pondere_jours": int(w / echu) if echu else 0,
                   "part_echue_pct": float(round(echu / tot * 100, 1)) if tot else 0.0},
        "tranches": buckets, "semaines": weeks, "tiers": tiers, "factures": items,
        "rappels": [i for i in items if i["rappel_du"]],
    }


def reminder_text(side: str, tiers: str, items: list[dict], societe: str) -> str:
    """Modèle de relance (client) ou de rappel de paiement interne (fournisseur). Montants déjà calculés."""
    from app.core.money import fmt
    total = sum((Decimal(i["reste"]) for i in items), ZERO)
    lignes = "\n".join(f"  - {i['libelle']} — échéance {parse_date(i['echeance']):%d/%m/%Y} — reste dû {fmt(Decimal(i['reste']))} DH"
                       for i in items)
    if side == "clients":
        return (f"Objet : relance — factures en attente de règlement\n\nMadame, Monsieur,\n\n"
                f"Sauf erreur de notre part, les factures suivantes restent à régler à {societe} :\n{lignes}\n\n"
                f"Total : {fmt(total)} DH.\n\nNous vous remercions de bien vouloir procéder au règlement ou de nous indiquer "
                f"la date prévue. Pour mémoire, la loi 69-21 encadre les délais de paiement entre commerçants (60 jours à défaut "
                f"d'accord, 120 jours au plus).\n\nCordialement,\nService comptabilité — {societe}")
    return (f"Rappel interne — règlements fournisseurs à programmer ({tiers})\n\n{lignes}\n\nTotal : {fmt(total)} DH.\n"
            f"Tout retard au-delà de l'échéance déclenche l'amende Loi 69-21 (taux directeur BAM + 0,85 % par mois entamé) "
            f"et doit figurer dans la déclaration trimestrielle.")
