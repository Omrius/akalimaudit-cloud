"""Trésorerie : rapprochement bancaire mois par mois, couverture des relevés, solde d'ouverture,
découvert, caisse jamais créditrice, TVA sur commissions bancaires. Déterministe."""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from app.core.config import starts
from app.core.dates import end_of_month, month_key
from app.core.money import ZERO, q
from app.engines.pieces import AN_JOURNALS, Piece
from app.ingestion.models import BankLine, Entry

MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]


def _mlab(mk: str) -> str:
    return f"{MOIS[int(mk[5:7]) - 1]} {mk[:4]}"


def _months(start: date, end: date) -> list[str]:
    out, d = [], date(start.year, start.month, 1)
    while d <= end:
        out.append(month_key(d))
        d = end_of_month(d) + timedelta(days=1)
    return out


def _anom(code, crit, msg, fp, **details):
    return {"code": code, "categorie": "Banque", "criticite": crit, "message": msg, "fingerprint": f"{code}|{fp}",
            "details": {k: (str(v) if isinstance(v, Decimal) else v) for k, v in details.items()}}


def monthly_reconciliation(entries: list[Entry], bank_by_account: dict[str, list[BankLine]], rules: dict,
                           start: date, end: date) -> dict:
    """Grille mensuelle par compte de banque : mouvements et solde de fin de mois, comptabilité contre relevé."""
    tol = Decimal(str(rules["banque"]["rapprochement"].get("tolerance_mensuelle_dh", "0.05")))
    # seuls les comptes tenus par une banque ont un relevé (5141 banques, 5146 Trésorerie générale…) ; 511x
    # (chèques et effets à encaisser, virements de fonds) sont des comptes de transit sans relevé
    pref = rules["banque"].get("prefixes_releve", ["5141", "5143", "5146"])
    accounts = sorted({e.account for e in entries if starts(e.account, pref)} | set(bank_by_account))
    months = _months(start, end)
    grids, anomalies = [], []
    for acc in accounts:
        gl = sorted((e for e in entries if e.account == acc and e.date <= end), key=lambda e: (e.date, e.line_no))
        bank = sorted(bank_by_account.get(acc, []), key=lambda b: (b.date_operation, b.line_no))
        has_stmt = bool(bank)
        opening_gl = sum((e.debit - e.credit for e in gl if e.date < start or e.journal in AN_JOURNALS), ZERO)
        rows = []
        cum = opening_gl
        for mk in months:
            g_in = sum((e.debit for e in gl if month_key(e.date) == mk and e.journal not in AN_JOURNALS and e.date >= start), ZERO)
            g_out = sum((e.credit for e in gl if month_key(e.date) == mk and e.journal not in AN_JOURNALS and e.date >= start), ZERO)
            cum += g_in - g_out
            bl = [b for b in bank if month_key(b.date_operation) == mk]
            b_in = sum((b.credit for b in bl), ZERO) if bl else None
            b_out = sum((b.debit for b in bl), ZERO) if bl else None
            b_sol = next((b.solde for b in reversed(bl) if b.solde is not None), None)
            last_day = max((b.date_operation for b in bl), default=None)
            if not has_stmt:
                status = "Sans mouvement" if g_in == 0 and g_out == 0 else "Sans relevé importé"
            elif not bl:
                status = "Sans mouvement" if g_in == 0 and g_out == 0 else "Relevé manquant"
            else:
                ok = abs(g_in - b_in) <= tol and abs(g_out - b_out) <= tol and (b_sol is None or abs(cum - b_sol) <= tol)
                status = "Rapproché" if ok else "Écart"
            rows.append({"mois": mk, "libelle": _mlab(mk), "gl_encaissements": str(q(g_in)), "gl_decaissements": str(q(g_out)),
                         "gl_solde_fin": str(q(cum)), "releve_encaissements": None if b_in is None else str(q(b_in)),
                         "releve_decaissements": None if b_out is None else str(q(b_out)),
                         "releve_solde_fin": None if b_sol is None else str(q(b_sol)), "releve_dernier_jour": last_day and last_day.isoformat(),
                         "ecart_encaissements": None if b_in is None else str(q(g_in - b_in)),
                         "ecart_decaissements": None if b_out is None else str(q(g_out - b_out)),
                         "ecart_solde": None if b_sol is None else str(q(cum - b_sol)), "statut": status})
            if status == "Relevé manquant":
                anomalies.append(_anom("BQ_MOIS_NON_RAPPROCHE", "Élevée",
                                       f"{acc} : {_mlab(mk)} non rapproché — aucun relevé pour ce mois alors que la comptabilité porte {q(g_in)} DH d'encaissements et {q(g_out)} DH de décaissements",
                                       f"{acc}|{mk}", compte=acc, mois=mk))
            elif status == "Écart":
                anomalies.append(_anom("BQ_MOIS_ECART", "Élevée",
                                       f"{acc} : écart en {_mlab(mk)} — encaissements {q(g_in - b_in)} DH, décaissements {q(g_out - b_out)} DH, solde de fin de mois {'n.d.' if b_sol is None else q(cum - b_sol)} DH",
                                       f"{acc}|{mk}", compte=acc, mois=mk))
        if has_stmt:
            last = bank[-1].date_operation
            if last < end - timedelta(days=int(rules["banque"].get("tolerance_couverture_jours", 3))):
                anomalies.append(_anom("BQ_COUVERTURE", "Moyenne",
                                       f"{acc} : le relevé s'arrête au {last:%d/%m/%Y} ; le solde au {end:%d/%m/%Y} n'est pas confirmé par la banque",
                                       f"{acc}|{end}", compte=acc, dernier_jour=last.isoformat(), fin_periode=end.isoformat()))
            first = bank[0]
            if first.solde is not None:
                stmt_open = first.solde - first.amount
                gl_before = sum((e.debit - e.credit for e in gl if e.date < first.date_operation), ZERO)
                if abs(stmt_open - gl_before) > tol:
                    anomalies.append(_anom("BQ_OUVERTURE", "Élevée",
                                           f"{acc} : solde d'ouverture du relevé {q(stmt_open)} DH ≠ solde comptable {q(gl_before)} DH avant le {first.date_operation:%d/%m/%Y} (écart {q(gl_before - stmt_open)} DH)",
                                           f"{acc}|{first.date_operation}", compte=acc, releve=stmt_open, comptable=gl_before))
        nb_sans = sum(1 for r in rows if r["statut"] == "Sans relevé importé")
        if nb_sans:
            anomalies.append(_anom("BQ_SANS_RELEVE", "Moyenne",
                                   f"{acc} : aucun relevé bancaire importé — {nb_sans} mois mouvementé(s) ne peuvent pas être rapprochés",
                                   f"{acc}|{start}", compte=acc, mois=nb_sans))
        grids.append({"compte": acc, "releve": has_stmt, "solde_ouverture_gl": str(q(opening_gl)), "mois": rows,
                      "nb_rapproches": sum(1 for r in rows if r["statut"] == "Rapproché"),
                      "nb_a_traiter": sum(1 for r in rows if r["statut"] in ("Relevé manquant", "Écart", "Sans relevé importé"))})
    return {"comptes": grids, "anomalies": anomalies}


def _daily_balances(entries: list[Entry], acc_pred) -> list[tuple[date, Decimal]]:
    by_day = defaultdict(lambda: ZERO)
    for e in entries:
        if acc_pred(e.account):
            by_day[e.date] += e.debit - e.credit
    out, cum = [], ZERO
    for d in sorted(by_day):
        cum += by_day[d]
        out.append((d, cum))
    return out


def overdraft_and_cash(entries: list[Entry], rules: dict, start: date, end: date) -> dict:
    """Découvert bancaire (par compte, au-delà de l'autorisation) et caisse créditrice (interdit)."""
    B = rules["banque"]
    auth = Decimal(str(B.get("decouvert_autorise_dh", 0)))
    anomalies, accounts = [], []
    scope = [e for e in entries if e.date <= end]
    for acc in sorted({e.account for e in scope if starts(e.account, B["prefixes_comptes"])}):
        days = _daily_balances(scope, lambda a, acc=acc: a == acc)
        neg = [(d, b) for d, b in days if d >= start and b < -auth]
        agios = sum((e.debit for e in scope if e.account.startswith("6311") and start <= e.date <= end), ZERO)
        info = {"compte": acc, "jours_debiteurs": len(neg), "solde_min": str(q(min((b for _, b in days if _ >= start), default=ZERO))),
                "date_min": None, "agios_periode": str(q(agios))}
        if neg:
            dmin, bmin = min(neg, key=lambda x: x[1])
            info["date_min"] = dmin.isoformat()
            months = sorted({month_key(d) for d, _ in neg})
            anomalies.append(_anom("BQ_DECOUVERT", "Moyenne",
                                   f"{acc} : compte à découvert à {len(neg)} date(s) ({', '.join(_mlab(m) for m in months)}), au plus bas {q(bmin)} DH le {dmin:%d/%m/%Y}"
                                   + (f" — aucune charge d'intérêts (6311) comptabilisée sur la période" if agios == 0 else ""),
                                   f"{acc}|{start}", compte=acc, solde_min=bmin, date_min=dmin.isoformat(), mois=months, autorisation=auth))
        accounts.append(info)
    cash_pref = B.get("prefixes_caisse", ["5161"])
    caisses = []
    for acc in sorted({e.account for e in scope if starts(e.account, cash_pref)}):
        days = _daily_balances(scope, lambda a, acc=acc: a == acc)
        neg = [(d, b) for d, b in days if d >= start and b < Decimal("-0.01")]
        caisses.append({"compte": acc, "solde_fin": str(q(days[-1][1] if days else ZERO)), "jours_crediteurs": len(neg)})
        for d, b in neg:
            anomalies.append({"code": "CAISSE_CREDITRICE", "categorie": "Trésorerie", "criticite": "Élevée",
                              "message": f"Caisse {acc} créditrice de {q(-b)} DH le {d:%d/%m/%Y} : sorties enregistrées avant les entrées de fonds",
                              "fingerprint": f"CAISSE|{acc}|{d}", "details": {"compte": acc, "date": d.isoformat(), "solde": str(q(b))}})
    return {"banques": accounts, "caisses": caisses, "anomalies": anomalies}


def commission_vat(pieces: list[Piece], rules: dict) -> dict:
    """Par compte de banque et par mois : la TVA sur commissions doit représenter le taux légal (10 %) des commissions."""
    B = rules["banque"]
    rate = Decimal(str(B.get("taux_tva_commissions", 10)))
    tolp = Decimal(str(B.get("tolerance_tva_commissions_points", 1)))
    seuil = Decimal(str(B.get("seuil_commissions_mensuel_dh", 20)))
    com_pref = B.get("prefixes_commissions", ["6147"])
    agg = defaultdict(lambda: [ZERO, ZERO])
    for p in pieces:
        if p.kind != "reglement":
            continue
        bank = next((l.account for l in p.lines if starts(l.account, B["prefixes_comptes"])), None)
        if not bank:
            continue
        k = (bank, month_key(p.date))
        agg[k][0] += p.sum(com_pref)
        agg[k][1] += sum((l.debit - l.credit for l in p.lines if starts(l.account, ["3455"])), ZERO)
    rows, anomalies = [], []
    for (bank, mk), (com, tva) in sorted(agg.items()):
        if com <= 0 and tva <= 0:
            continue
        eff = q(tva / com * 100) if com else None
        ok = com < seuil or (eff is not None and abs(eff - rate) <= tolp)
        rows.append({"compte": bank, "mois": mk, "commissions": str(q(com)), "tva": str(q(tva)), "taux": None if eff is None else str(eff),
                     "attendu": str(q(com * rate / 100)), "ok": ok})
        if not ok:
            anomalies.append({"code": "BQ_TVA_COMMISSIONS", "categorie": "TVA", "criticite": "Moyenne",
                              "message": f"{bank} — {_mlab(mk)} : TVA sur commissions bancaires {q(tva)} DH pour {q(com)} DH de commissions "
                                         f"({'—' if eff is None else str(eff) + ' %'} au lieu de {rate} % ; attendu {q(com * rate / 100)} DH)",
                              "fingerprint": f"BQTVACOM|{bank}|{mk}", "details": {"compte": bank, "mois": mk, "commissions": str(q(com)), "tva": str(q(tva))}})
    return {"rows": rows, "anomalies": anomalies}
