"""Orchestrateur : exécute tous les moteurs déterministes sur un dossier (entité × période)."""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal

from app.core.config import starts
from app.core.money import ZERO, q
from app.engines import declaration_tva, loi6921, qualite, rapprochement, situation, social, tresorerie, tva, tva_croisee
from app.engines.pieces import build_pieces
from app.ingestion.models import BankLine, Entry


def apply_recurring(anomalies: list[dict], rules_db: list[dict]) -> None:
    """Règles récurrentes de justification (par compte / tiers / libellé)."""
    for a in anomalies:
        for r in rules_db:
            if r.get("type") != "justification" or not r.get("actif", True):
                continue
            if r.get("code") and r["code"] != a["code"]:
                continue
            d = a.get("details", {})
            hay = " ".join(str(x) for x in (d.get("libelle", ""), d.get("compte", ""), " ".join(d.get("comptes", []) or []), a["message"]))
            if re.search(r["motif"], hay, re.I):
                a["auto_justification"] = f"Règle #{r['id']} : {r['justification']}"
                break


def monthly_series(entries: list[Entry], rules: dict) -> list[dict]:
    """CA (71), charges d'exploitation (61), résultat d'exploitation et flux bancaires par mois."""
    from app.core.dates import month_key
    from app.engines.pieces import AN_JOURNALS
    bank_pref = rules["banque"]["prefixes_comptes"]
    m = defaultdict(lambda: {"ca": ZERO, "charges": ZERO, "encaissements": ZERO, "decaissements": ZERO})
    for e in entries:
        if e.journal in AN_JOURNALS:
            continue
        k = m[month_key(e.date)]
        if e.account.startswith("71"):
            k["ca"] += e.credit - e.debit
        elif e.account.startswith("61"):
            k["charges"] += e.debit - e.credit
        elif starts(e.account, bank_pref):
            k["encaissements"] += e.debit
            k["decaissements"] += e.credit
    return [{"mois": mk, **{kk: str(q(v)) for kk, v in vals.items()}, "resultat_exploitation": str(q(vals["ca"] - vals["charges"]))}
            for mk, vals in sorted(m.items())]


def run_analysis(entries: list[Entry], rules: dict, start: date, end: date,
                 bank_lines: list[BankLine] | None = None, bank_account: str | None = None,
                 estimations: list[dict] | None = None, rules_db: list[dict] | None = None,
                 days_since_import: int | None = None, import_quality: list[dict] | None = None,
                 bank_by_account: dict | None = None, declared: dict | None = None,
                 tva_sources: dict | None = None) -> dict:
    scope = [e for e in entries if e.date <= end]
    period = [e for e in scope if e.date >= start]
    pieces, piece_issues = build_pieces(scope, rules)
    pieces_period = [p for p in pieces if start <= p.date <= end]

    anomalies: list[dict] = []
    anomalies += [i for i in piece_issues if start <= date.fromisoformat(i["details"]["date"]) <= end]
    anomalies += tva.control_pieces(pieces_period, rules)
    anomalies += tva.control_balances(scope, rules, end)
    anomalies += [a for a in tva.control_credit_chain(scope, rules) if start <= date.fromisoformat(a["details"]["date"]) <= end]

    fourn = loi6921.analyse_side(scope, rules, "fournisseurs", end, start)
    clients = loi6921.analyse_side(scope, rules, "clients", end, start)
    anomalies += fourn["anomalies"] + clients["anomalies"]

    # lien Loi 69-21 -> TVA encaissement
    line_to_piece = {l.line_no: p for p in pieces for l in p.lines}
    open_keys, pay_dates = set(), {}
    for r in fourn["rows"]:
        p = line_to_piece.get(r["ligne"])
        if not p:
            continue
        if Decimal(r["reste"]) > 0:
            open_keys.add(p.key)
        if r["dernier_reglement"]:
            pay_dates[p.key] = date.fromisoformat(r["dernier_reglement"])
    anomalies += tva.control_encaissement(pieces_period, open_keys, pay_dates, rules)
    QUAL = {"GL_DOUBLON": ("Qualité GL", "Faible"), "GL_DECIMALES": ("Qualité GL", "Faible"),
            "BQ_DECIMALES": ("Banque", "Faible"), "BQ_DOUBLON": ("Banque", "Moyenne"), "BQ_RUPTURE_SOLDE": ("Banque", "Élevée")}
    for q_ in (import_quality or []):
        if q_["code"] in QUAL:
            cat_, crit_ = QUAL[q_["code"]]
            anomalies.append({**q_, "categorie": cat_, "criticite": crit_,
                              "fingerprint": q_["code"] + "|" + "|".join(str(v) for v in q_["details"].values())})

    # Banque
    bank_pref = rules["banque"]["prefixes_comptes"]
    bank_accounts = Counter(e.account for e in scope if starts(e.account, bank_pref))
    acc = bank_account or (bank_accounts.most_common(1)[0][0] if bank_accounts else None)
    gl_bank_total = q(sum((e.debit - e.credit for e in scope if starts(e.account, bank_pref)), ZERO))
    recon, drafts = None, []
    names = loi6921.tiers_names(scope)
    if bank_lines and acc:
        gl_lines = [e for e in scope if e.account == acc]
        recon = rapprochement.reconcile(bank_lines, gl_lines, rules)
        journal = Counter(e.journal for e in gl_lines).most_common(1)[0][0] if gl_lines else "BQ"
        open_items = [r for r in fourn["rows"] + clients["rows"] if Decimal(r["reste"]) > 0]
        drafts = rapprochement.build_draft(recon, bank_lines, acc, journal, rules,
                                           [r for r in (rules_db or []) if r.get("type") == "brouillard"], open_items, names)
        s = recon["summary"]
        if s["ecart_residuel_inexplique"] not in (None, "0.00"):
            anomalies.append({"code": "BQ_ECART_RESIDUEL", "categorie": "Banque", "criticite": "Élevée",
                              "message": f"Écart de rapprochement inexpliqué de {s['ecart_residuel_inexplique']} DH au {s['date_arrete']}",
                              "details": s, "fingerprint": f"BQ_ECART|{acc}|{s['date_arrete']}"})
        for b in recon["bank_rows"]:
            if b["statut"].startswith("Non"):
                anomalies.append({"code": "BQ_NON_COMPTABILISE", "categorie": "Banque", "criticite": "Moyenne",
                                  "message": f"Opération bancaire du {b['date_operation']} « {b['libelle']} » ({b['montant']} DH) absente du {acc}",
                                  "details": {"libelle": b["libelle"], "compte": acc, "date": b["date_operation"], "montant": b["montant"]},
                                  "fingerprint": f"BQ_NC|{acc}|{b['date_operation']}|{b['montant']}|{b['libelle'][:30]}"})

    # Trésorerie : rapprochement mois par mois, couverture, ouverture, découvert, caisse, TVA sur commissions
    by_acc = dict(bank_by_account or {})
    if bank_lines and acc and acc not in by_acc:
        by_acc[acc] = bank_lines
    monthly = tresorerie.monthly_reconciliation(scope, by_acc, rules, start, end)
    cash = tresorerie.overdraft_and_cash(scope, rules, start, end)
    comvat = tresorerie.commission_vat(pieces_period, rules)
    anomalies += monthly["anomalies"] + cash["anomalies"] + comvat["anomalies"]
    # TVA : déclaration reconstituée, importations ; paie ; qualité
    decl = declaration_tva.reconstitute(clients["rows"], fourn["rows"], pieces, scope, rules, start, end, declared)
    imp = qualite.imports(pieces_period, rules)
    soc = social.obligations(pieces, rules, start, end)
    seq = qualite.invoice_sequences(pieces_period, rules)
    usual = qualite.usual_accounts(pieces_period, rules)
    anomalies += decl["anomalies"] + imp["anomalies"] + soc["anomalies"] + seq["anomalies"] + usual["anomalies"]
    # TVA vérifiée : fichiers de l'équipe et déclarations EDI croisés avec le Grand Livre
    verif = tva_croisee.analyse(tva_sources or {}, scope, pieces, fourn["rows"], clients["rows"], decl, rules, start, end)
    anomalies += verif["anomalies"]

    # Situation provisoire
    cpc = situation.cpc(scope, rules, start, end, estimations, include_estimations=True)
    start_bal, src = (Decimal(recon["summary"]["solde_releve"]), "Relevé bancaire") if recon and recon["summary"]["solde_releve"] else (gl_bank_total, "Grand Livre (comptes 514x)")
    # factures déjà soldées au relevé (proposition de lettrage du brouillard) : exclues pour éviter un double compte
    settled = {int(m.group(1)) for d in drafts for m in [re.search(r"ligne GL (\d+)", d.get("lettrage_propose") or "")] if m}
    open_c = [r for r in clients["rows"] if Decimal(r["reste"]) > 0 and r["ligne"] not in settled]
    open_f = [r for r in fourn["rows"] if Decimal(r["reste"]) > 0 and r["ligne"] not in settled]
    treso = situation.treasury(start_bal, src, end, open_c, open_f, estimations or [], rules)
    rai_gl = abs(Decimal((cpc["resultats_gl_seul"] or cpc["resultats"])["resultat_avant_impot"]))
    est_w = float(Decimal(cpc["poids_estimations"]) / (rai_gl + Decimal(cpc["poids_estimations"]))) if Decimal(cpc["poids_estimations"]) else 0.0
    comp = situation.completeness(rules, recon["summary"]["taux_rapprochement"] if recon else None,
                                  days_since_import, situation.lettrage_ratio(scope, rules, end), est_w)
    apply_recurring(anomalies, rules_db or [])
    for a in anomalies:
        a.setdefault("fingerprint", a["code"] + "|" + a["message"][:80])

    tva_months = tva.monthly_summary(period, pieces_period, rules)
    serie = monthly_series(period, rules)
    crit = Counter(a["criticite"] for a in anomalies)
    cat = Counter(a["categorie"] for a in anomalies)
    kpis = {
        "ecritures_analysees": len(period),
        "periode": {"debut": start.isoformat(), "fin": end.isoformat()},
        "derniere_ecriture": max((e.date for e in scope), default=end).isoformat(),
        "solde_banque_gl": str(gl_bank_total),
        "solde_releve": recon["summary"]["solde_releve"] if recon else None,
        "ecart_banque": recon["summary"]["ecart_brut"] if recon else None,
        "anomalies_tva": cat.get("TVA", 0),
        "anomalies_par_categorie": dict(cat), "anomalies_par_criticite": dict(crit),
        "retards_fournisseurs": fourn["summary"]["nb_retard"], "amende_6921": fourn["summary"]["amende_totale"],
        "retards_clients": clients["summary"]["nb_retard"], "creances_echues": clients["summary"]["echu_non_regle"],
        "resultat_provisoire": cpc["resultats"]["resultat_avant_impot"],
        "chiffre_affaires": cpc["resultats"]["chiffre_affaires"],
        "tresorerie_30j": next((h["solde_projete"] for h in treso["horizons"] if h["horizon"] == "30 jours"), None),
        "completude": comp["score"], "badge": comp["badge"],
        "mois_a_rapprocher": sum(g["nb_a_traiter"] for g in monthly["comptes"]),
        "comptes_banque_sans_releve": sum(1 for g in monthly["comptes"] if not g["releve"]),
        "effets_en_circulation": fourn["summary"].get("effets_en_circulation"),
        "caisse_crediteur_jours": sum(c["jours_crediteurs"] for c in cash["caisses"]),
        "social_a_traiter": sum(1 for r in soc["rows"] if r["statut"] in ("Non réglé", "Réglé en retard")),
        "tva_ecarts_declaration": len(decl["anomalies"]),
    }
    return {"kpis": kpis, "anomalies": anomalies, "tva_mensuelle": tva_months,
            "loi6921": {"fournisseurs": fourn, "clients": clients},
            "rapprochement": recon, "brouillard": drafts, "cpc": cpc, "tresorerie": treso,
            "completude": comp, "comptes_banque": dict(bank_accounts), "compte_banque_rapproche": acc,
            "serie_mensuelle": serie, "banque_mensuelle": monthly, "caisse_decouvert": cash, "tva_commissions": comvat,
            "declaration_tva": decl, "tva_verifiee": {k: v for k, v in verif.items() if k != "anomalies"}, "importations": imp, "social": soc, "numerotation": seq, "comptes_habituels": usual,
            "suggestions_regles": rapprochement.recurring_candidates([e for e in scope if acc and e.account == acc])}
