"""Moteur Délais de paiement — Loi 69-21 (art. 78-1 et s. Code de commerce).

Reconstitue facture ↔ échéance ↔ règlement par compte tiers :
1. par lettrage (allocation FIFO des règlements aux factures d'un même code de lettrage) ;
2. à défaut, FIFO sur les lignes non lettrées (comptes auxiliaires uniquement — pas sur un compte collectif).
Gère les règlements partiels : chaque fraction est datée et évaluée séparément.

Amende (au profit du Trésor) = montant TTC réglé hors délai (ou échu non réglé) ×
   [taux directeur BAM à la fin du 1er mois de retard + 0,85 % × (mois ou fractions de mois supplémentaires)].
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from app.core.config import starts
from app.core.dates import add_months, months_started, parse_date
from app.core.money import ZERO, q
from app.engines.pieces import AN_JOURNALS
from app.ingestion.models import Entry

HUNDRED = Decimal("100")
GENERIC = {"FAC", "FA", "FACT", "FACTURE", "VIRT", "VIR", "RECU", "RECUS", "DE", "DU", "LA", "LE", "REGL", "REG",
           "CHQ", "CHEQUE", "REMISE", "AVOIR", "AVN", "FN", "N", "NO", "SARL", "SA", "STE", "PAIEMENT", "ENC", "EFFET",
           "PRELEV", "OP", "ACOMPTE", "SOLDE", "VERS", "AU", "LCN", "VERSEMENT", "TRAITE", "NF", "BL", "MAROC"}


@dataclass
class Invoice:
    account: str
    entry: Entry
    ttc: Decimal
    due: date
    due_basis: str
    allocations: list = field(default_factory=list)   # (date, montant, ligne)
    origin_unknown: bool = False

    @property
    def paid(self) -> Decimal:
        return sum((a[1] for a in self.allocations), ZERO)

    @property
    def remaining(self) -> Decimal:
        return self.ttc - self.paid


def bam_rate(rules: dict, d: date) -> Decimal:
    table = sorted(rules["loi_69_21"]["taux_directeur_bam"], key=lambda r: r["depuis"])
    rate = Decimal(str(table[0]["taux_pct"]))
    for r in table:
        if parse_date(r["depuis"]) <= d:
            rate = Decimal(str(r["taux_pct"]))
    return rate


def penalty(amount: Decimal, due: date, paid_or_ref: date, rules: dict) -> tuple[int, Decimal, Decimal]:
    """Retourne (mois de retard entamés, taux total %, amende)."""
    months = months_started(due, paid_or_ref)
    if months == 0:
        return 0, ZERO, ZERO
    first = bam_rate(rules, add_months(due, 1))
    maj = Decimal(str(rules["loi_69_21"]["majoration_mois_supplementaire_pct"]))
    rate = first + maj * (months - 1)
    return months, rate, q(amount * rate / HUNDRED)


def tiers_names(entries: list[Entry]) -> dict[str, list[str]]:
    """Nom probable d'un compte auxiliaire : mots récurrents de ses libellés."""
    by_acc = defaultdict(list)
    for e in entries:
        by_acc[e.account].append(e.libelle)
    out = {}
    for acc, libs in by_acc.items():
        cnt = Counter()
        for lib in libs:
            words = {w for w in re.findall(r"[A-Z][A-Z0-9&'\-]{2,}", lib.upper()) if w not in GENERIC and not any(ch.isdigit() for ch in w)}
            cnt.update(words)
        n = len(libs)
        out[acc] = [w for w, c in cnt.most_common(4) if c >= max(1, n * 0.4)]
    return out


def _is_collective(account: str, entries: list[Entry]) -> bool:
    return account.endswith("0000") and len({e.libelle.split()[-1] if e.libelle.split() else "" for e in entries}) > 5


def analyse_side(entries: list[Entry], rules: dict, side: str, ref_date: date, period_start: date | None = None) -> dict:
    """side = 'fournisseurs' | 'clients'."""
    L = rules["loi_69_21"]
    prefixes = L["prefixes_fournisseurs"] if side == "fournisseurs" else L["prefixes_clients"]
    tiers_lines = defaultdict(list)
    for e in entries:
        if starts(e.account, prefixes) and e.date <= ref_date:
            tiers_lines[e.account].append(e)
    default = int(L["delai_defaut_jours"])
    plafond = int(L["plafond_conventionnel_jours"])
    per_tiers = L.get("delais_par_tiers", {})
    excl = L.get("exclusion_petites_factures") or {}
    excl_before = parse_date(excl.get("emises_avant")) if excl else None
    excl_max = Decimal(str(excl.get("montant_ttc_max_dh", 0))) if excl else ZERO
    names = tiers_names(entries) if entries else {}
    # --- Effets (LCN) : le règlement n'est effectif qu'au débit (fournisseur) / à l'encaissement (client) de l'effet
    E = rules.get("effets", {})
    eff_pref = E.get("prefixes_fournisseurs", ["4415"]) if side == "fournisseurs" else E.get("prefixes_clients", ["3425"])
    bank_pref = rules["banque"]["prefixes_comptes"] + ["516"]
    by_piece = defaultdict(list)
    for e in entries:
        by_piece[e.piece_key].append(e)
    # journaux de banque : ceux qui mouvementent un compte 514x/516x (les exports Sage omettent parfois la contrepartie)
    bank_journals = {e.journal for e in entries if starts(e.account, bank_pref)}
    # lignes de dénouement : 4415 débité (fournisseur) / 3425 crédité (client) dans une pièce ou un journal de banque
    settle_pool = sorted((e for e in entries if starts(e.account, eff_pref) and e.date <= ref_date and
                          ((e.debit > 0) if side == "fournisseurs" else (e.credit > 0)) and
                          (e.journal in bank_journals or any(starts(x.account, bank_pref) for x in by_piece[e.piece_key]))),
                         key=lambda e: (e.date, e.line_no))
    used_settle: set[int] = set()
    effets: list[dict] = []

    def effet_of(pay_line: Entry, amt: Decimal):
        """Retourne (date effective, info) si le règlement est une remise d'effet, sinon None."""
        mates = [x for x in by_piece[pay_line.piece_key] if starts(x.account, eff_pref) and abs((x.debit + x.credit) - amt) <= Decimal("0.01")]
        if not mates or pay_line.journal in bank_journals or any(starts(x.account, bank_pref) for x in by_piece[pay_line.piece_key]):
            return None
        for st in settle_pool:
            if st.line_no in used_settle or st.date < pay_line.date or abs((st.debit + st.credit) - amt) > Decimal("0.01"):
                continue
            used_settle.add(st.line_no)
            return st.date, {"emission": pay_line.date.isoformat(), "denouement": st.date.isoformat(), "statut": "Dénoué", "compte_effet": mates[0].account}
        return ref_date, {"emission": pay_line.date.isoformat(), "denouement": None, "statut": "En circulation", "compte_effet": mates[0].account}

    rows, anomalies = [], []
    for acc, lines in sorted(tiers_lines.items()):
        lines.sort(key=lambda e: (e.date, e.line_no))
        collective = _is_collective(acc, lines)
        inv_is_credit = side == "fournisseurs"
        delay = int(per_tiers.get(acc, default))
        if delay > plafond:
            anomalies.append({"code": "L6921_DELAI_SUP_PLAFOND", "categorie": "Loi 69-21", "criticite": "Élevée",
                              "message": f"Délai paramétré {delay} j pour {acc} > plafond conventionnel {plafond} j",
                              "details": {"compte": acc, "delai": delay}, "fingerprint": f"L6921_DELAI|{acc}"})
        invoices, payments = [], []
        for e in lines:
            amt = (e.credit - e.debit) if inv_is_credit else (e.debit - e.credit)
            if amt > 0:
                due_basis = "date d'échéance" if e.date_echeance else f"date pièce + {delay} j"
                base_date = e.date_piece or e.date
                due = e.date_echeance or (base_date + timedelta(days=delay))
                invoices.append(Invoice(acc, e, amt, due, due_basis, origin_unknown=e.journal in AN_JOURNALS))
            elif amt < 0:
                ef = effet_of(e, -amt)
                if ef is None:
                    payments.append([e, -amt, e.date])
                else:
                    eff_date, info = ef
                    effets.append({**info, "compte": acc, "tiers": " ".join(names.get(acc, [])) or _name_from_libelle(e.libelle),
                                   "libelle": e.libelle, "montant": str(-amt), "ligne": e.line_no,
                                   "jours_circulation": ((parse_date(info["denouement"]) if info["denouement"] else ref_date) - e.date).days})
                    if info["statut"] == "Dénoué":
                        payments.append([e, -amt, eff_date])
                    # effet en circulation : les fonds ne sont pas encore à disposition, la facture reste ouverte

        def allocate(invs, pays):
            invs = sorted(invs, key=lambda i: (i.entry.date, i.entry.line_no))
            pays = sorted(pays, key=lambda p: (p[2], p[0].line_no))
            for pay in pays:
                for inv in invs:
                    if pay[1] <= ZERO:
                        break
                    if inv.remaining <= ZERO:
                        continue
                    a = min(inv.remaining, pay[1])
                    inv.allocations.append((pay[2], a, pay[0].line_no, pay[0].journal))
                    pay[1] -= a

        letters_i, letters_p = defaultdict(list), defaultdict(list)
        free_i, free_p = [], []
        for inv in invoices:
            (letters_i[inv.entry.lettrage] if inv.entry.lettrage else free_i).append(inv)
        for pay in payments:
            (letters_p[pay[0].lettrage] if pay[0].lettrage else free_p).append(pay)
        for letter, invs in letters_i.items():
            allocate(invs, letters_p.pop(letter, []))
        if not collective:
            allocate(free_i + [i for v in letters_i.values() for i in v if i.remaining > 0],
                     free_p + [p for v in letters_p.values() for p in v if p[1] > 0])

        for inv in invoices:
            e = inv.entry
            tname = " ".join(names.get(acc, [])) if not collective else _name_from_libelle(e.libelle)
            excluded = bool(excl_before and (e.date_piece or e.date) < excl_before and inv.ttc <= excl_max and not inv.origin_unknown)
            late_amount, amende, max_months, max_days = ZERO, ZERO, 0, 0
            detail = []
            for (pdate, a, lno, jr) in inv.allocations:
                if pdate > inv.due:
                    m, rate, fine = penalty(a, inv.due, pdate, rules)
                    days = (pdate - inv.due).days
                    late_amount += a
                    amende += ZERO if excluded else fine
                    max_months, max_days = max(max_months, m), max(max_days, days)
                    detail.append({"date": pdate.isoformat(), "journal": jr, "montant": str(a), "jours_retard": days, "mois": m,
                                   "taux_pct": str(rate), "amende": str(ZERO if excluded else fine)})
                else:
                    detail.append({"date": pdate.isoformat(), "journal": jr, "montant": str(a), "jours_retard": 0, "mois": 0, "taux_pct": "0", "amende": "0"})
            rem = inv.remaining
            open_fine = ZERO
            if rem > ZERO and ref_date > inv.due:
                m, rate, fine = penalty(rem, inv.due, ref_date, rules)
                open_fine = ZERO if excluded else fine
                max_months = max(max_months, m)
                max_days = max(max_days, (ref_date - inv.due).days)
            if rem > ZERO:
                status = "Échue non réglée" if ref_date > inv.due else "Ouverte non échue"
            elif late_amount > 0:
                status = "Réglée en retard"
            else:
                status = "Réglée dans le délai"
            last_pay = max((a[0] for a in inv.allocations), default=None)
            row = {
                "compte": acc, "tiers": tname, "ligne": e.line_no, "journal": e.journal, "piece": e.piece,
                "libelle": e.libelle, "date_facture": e.date.isoformat(), "echeance": inv.due.isoformat(),
                "base_echeance": inv.due_basis + (" (report à-nouveau : date d'origine inconnue)" if inv.origin_unknown else ""),
                "ttc": str(inv.ttc), "regle": str(inv.paid), "reste": str(rem),
                "dernier_reglement": last_pay.isoformat() if last_pay else None,
                "jours_retard": max_days, "mois_retard": max_months,
                "montant_regle_hors_delai": str(late_amount), "amende_reglements": str(q(amende)),
                "amende_estimee_ouverte": str(q(open_fine)), "amende_totale": str(q(amende + open_fine)),
                "statut": status, "exclu_petite_facture": excluded, "lettrage": e.lettrage,
                "partiel": len(inv.allocations) > 1 or (rem > 0 and inv.paid > 0),
                "collectif": collective, "reglements": detail,
            }
            if period_start and e.date < period_start and rem <= 0 and (last_pay is None or last_pay < period_start):
                continue  # facture soldée avant la période
            rows.append(row)
            if rem > ZERO and ref_date > inv.due and (ref_date - inv.due).days > 180:
                anomalies.append({"code": "L6921_A_QUALIFIER", "categorie": "Loi 69-21", "criticite": "Moyenne",
                                  "message": f"{side[:-1].capitalize()} {acc} {tname} : « {e.libelle} » échue depuis {(ref_date - inv.due).days} j, reste {rem} DH — litige / exclusion à qualifier",
                                  "details": {"compte": acc, "ligne": e.line_no, "reste": str(rem)},
                                  "fingerprint": f"L6921_QUAL|{acc}|{e.line_no}"})
        unalloc = sum((p[1] for p in payments if p[1] > 0), ZERO)
        if unalloc > Decimal("1") and not collective:
            anomalies.append({"code": "L6921_REGLEMENT_NON_AFFECTE", "categorie": "Loi 69-21", "criticite": "Faible",
                              "message": f"{acc} {' '.join(names.get(acc, []))} : {unalloc} DH de règlements/avances sans facture rattachée",
                              "details": {"compte": acc, "montant": str(unalloc)}, "fingerprint": f"L6921_NONAFF|{acc}"})

    # agrégats
    def s(key, filt=lambda r: True):
        return q(sum((Decimal(r[key]) for r in rows if filt(r)), ZERO))
    summary = {
        "nb_factures": len(rows),
        "nb_retard": sum(1 for r in rows if r["statut"] in ("Réglée en retard", "Échue non réglée")),
        "nb_echues_non_reglees": sum(1 for r in rows if r["statut"] == "Échue non réglée"),
        "encours": str(s("reste")),
        "echu_non_regle": str(s("reste", lambda r: r["statut"] == "Échue non réglée")),
        "regle_hors_delai": str(s("montant_regle_hors_delai")),
        "amende_totale": str(s("amende_totale")),
        "delai_moyen_reglement_jours": _avg_delay(rows),
    }
    if side == "fournisseurs" and Decimal(summary["amende_totale"]) > 0:
        anomalies.append({"code": "L6921_AMENDE_ESTIMEE", "categorie": "Loi 69-21", "criticite": "Élevée",
                          "message": f"Amende Loi 69-21 estimée : {summary['amende_totale']} DH ({summary['nb_retard']} factures fournisseurs hors délai)",
                          "details": summary, "fingerprint": "L6921_AMENDE|fournisseurs"})
    for ef in effets:
        if ef["statut"] == "En circulation" and ef["jours_circulation"] > 120:
            anomalies.append({"code": "EFFET_CIRCULATION_LONGUE", "categorie": "Loi 69-21", "criticite": "Moyenne",
                              "message": f"Effet {ef['libelle']} ({ef['montant']} DH) émis le {ef['emission']} toujours en circulation après {ef['jours_circulation']} j",
                              "details": ef, "fingerprint": f"EFFET_LONG|{ef['ligne']}"})
    summary["effets_en_circulation"] = str(q(sum((Decimal(x["montant"]) for x in effets if x["statut"] == "En circulation"), ZERO)))
    summary["nb_effets"] = len(effets)
    return {"side": side, "rows": rows, "summary": summary, "anomalies": anomalies, "effets": effets}


def _avg_delay(rows) -> int | None:
    vals = []
    for r in rows:
        if r["dernier_reglement"] and Decimal(r["reste"]) <= 0 and "inconnue" not in r["base_echeance"]:
            vals.append((parse_date(r["dernier_reglement"]) - parse_date(r["date_facture"])).days)
    return round(sum(vals) / len(vals)) if vals else None


def _name_from_libelle(lib: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z&'\-]{2,}", lib) if w.upper() not in GENERIC]
    return " ".join(words[:3])


def quarterly_statement(rows: list[dict], year: int, quarter: int, rules: dict) -> list[dict]:
    """État préparatoire de la déclaration trimestrielle : factures réglées hors délai dans le trimestre
    et factures échues non réglées à la fin du trimestre."""
    start = date(year, 3 * (quarter - 1) + 1, 1)
    end = add_months(start, 3) - timedelta(days=1)
    out = []
    for r in rows:
        due = parse_date(r["echeance"])
        for reg in r["reglements"]:
            d = parse_date(reg["date"])
            if start <= d <= end and reg["jours_retard"] > 0:
                out.append({**{k: r[k] for k in ("compte", "tiers", "libelle", "date_facture", "echeance", "ttc")},
                            "nature": "Réglée hors délai", "date_reglement": reg["date"], "montant": reg["montant"],
                            "mois_retard": reg["mois"], "amende": reg["amende"]})
        # échues non réglées à fin de trimestre (reconstituées : TTC - règlements jusqu'à la fin du trimestre)
        paid_by_end = sum((Decimal(g["montant"]) for g in r["reglements"] if parse_date(g["date"]) <= end), ZERO)
        rem_end = Decimal(r["ttc"]) - paid_by_end
        if rem_end > 0 and due < end and parse_date(r["date_facture"]) <= end:
            m, rate, fine = penalty(rem_end, due, end, rules)
            out.append({**{k: r[k] for k in ("compte", "tiers", "libelle", "date_facture", "echeance", "ttc")},
                        "nature": "Échue non réglée à fin de trimestre", "date_reglement": None, "montant": str(rem_end),
                        "mois_retard": m, "amende": str(ZERO if r["exclu_petite_facture"] else fine)})
    return out
