"""Charges sociales et fiscales de la paie : chaque mois de paie doit être réglé dans le délai légal du mois suivant
(CNSS/AMO avant le 10 du mois suivant ; IR retenu à la source avant la fin du mois suivant)."""
from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date
from decimal import Decimal

from app.core.config import starts
from app.core.dates import add_months, month_key
from app.core.money import ZERO, q
from app.engines.pieces import Piece
from app.engines.tresorerie import _mlab


def obligations(pieces: list[Piece], rules: dict, start: date, end: date) -> dict:
    rows, anomalies = [], []
    for ob in rules.get("obligations_sociales", []):
        pref = ob["prefixes"]
        liab = defaultdict(lambda: ZERO)
        pays = []
        for p in pieces:
            if p.kind == "an":
                continue
            amt_c = sum((l.credit - l.debit for l in p.lines if starts(l.account, pref)), ZERO)
            if p.kind == "reglement":
                amt = sum((l.debit - l.credit for l in p.lines if starts(l.account, pref)), ZERO)
                if amt > 0:
                    pays.append([p.date, amt])
            elif amt_c > 0 and p.date <= end:
                liab[month_key(p.date)] += amt_c
        pays.sort()
        for mk in sorted(liab):
            y, m = int(mk[:4]), int(mk[5:])
            nxt = add_months(date(y, m, 1), 1)
            due = date(nxt.year, nxt.month, min(int(ob.get("jour_limite_mois_suivant", 10)), calendar.monthrange(nxt.year, nxt.month)[1]))
            rest, paid_dates = liab[mk], []
            for pay in pays:
                if rest <= 0:
                    break
                if pay[1] <= 0:
                    continue
                a = min(rest, pay[1])
                pay[1] -= a
                rest -= a
                paid_dates.append(pay[0])
            last = max(paid_dates) if paid_dates else None
            if rest > Decimal("1"):
                st = "Non réglé" if end > due else "À régler"
            elif last and last > due:
                st = "Réglé en retard"
            else:
                st = "Réglé dans le délai"
            r = {"code": ob["code"], "libelle": ob["libelle"], "mois": mk, "mois_libelle": _mlab(mk), "montant": str(q(liab[mk])),
                 "echeance": due.isoformat(), "dernier_paiement": last and last.isoformat(), "reste": str(q(max(rest, ZERO))),
                 "jours_retard": ((last or end) - due).days if st in ("Réglé en retard", "Non réglé") else 0, "statut": st}
            rows.append(r)
            if date(y, m, 1) < start:
                continue
            if st == "Non réglé":
                anomalies.append({"code": "SOC_NON_REGLE", "categorie": "Paie", "criticite": "Élevée",
                                  "message": f"{ob['libelle']} de {_mlab(mk)} : {q(rest)} DH non réglés (échéance {due:%d/%m/%Y}) — pénalités et majorations de retard",
                                  "fingerprint": f"SOCNR|{ob['code']}|{mk}", "details": r})
            elif st == "Réglé en retard":
                anomalies.append({"code": "SOC_RETARD", "categorie": "Paie", "criticite": "Moyenne",
                                  "message": f"{ob['libelle']} de {_mlab(mk)} réglé le {last:%d/%m/%Y}, {r['jours_retard']} j après l'échéance du {due:%d/%m/%Y}",
                                  "fingerprint": f"SOCRET|{ob['code']}|{mk}", "details": r})
    return {"rows": rows, "anomalies": anomalies}
