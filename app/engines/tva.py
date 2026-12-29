"""Moteur de contrôle TVA — PCG marocain. 100 % déterministe."""
from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from itertools import combinations

from app.core.config import starts
from app.core.dates import month_key
from app.core.money import ZERO, q
from app.engines.pieces import Piece
from app.ingestion.models import Entry

HUNDRED = Decimal("100")


def _anom(code, crit, msg, piece: Piece | None = None, fp: str = "", **details):
    d = piece.ref() if piece else {}
    d.update({k: (str(v) if isinstance(v, Decimal) else v) for k, v in details.items()})
    return {"code": code, "categorie": "TVA", "criticite": crit, "message": msg, "details": d,
            "fingerprint": f"{code}|{fp or (piece.key if piece else '')}"}


def match_rate(tva: Decimal, base: Decimal, rates, tol_pts: Decimal) -> Decimal | None:
    if base == ZERO:
        return None
    r = tva / base * HUNDRED
    for t in rates:
        if abs(r - Decimal(str(t))) <= tol_pts:
            return Decimal(str(t))
    return None


def explain_mixed(tva: Decimal, base_lines: list[Decimal], rates, tol_dh: Decimal) -> tuple[Decimal, list[Decimal]] | None:
    """Cherche un sous-ensemble de lignes de base taxé à un taux standard (facture mixte : débours, timbre...)."""
    n = len(base_lines)
    if n < 2 or n > 10:
        return None
    for t in rates:
        if t == 0:
            continue
        td = Decimal(str(t))
        for k in range(n - 1, 0, -1):
            for combo in combinations(base_lines, k):
                if abs(q(sum(combo) * td / HUNDRED) - tva) <= tol_dh:
                    return td, list(combo)
    return None


def control_pieces(pieces: list[Piece], rules: dict) -> list[dict]:
    t = rules["tva"]
    c = t["comptes"]
    rates = t["taux_standards"]
    tol_pts = Decimal(str(t["tolerance_taux_points"]))
    tol_dh = Decimal(str(t["tolerance_montant_dh"]))
    seuil_sans_tva = Decimal(str(t["seuil_alerte_charge_sans_tva_dh"]))
    out: list[dict] = []
    for p in pieces:
        if p.kind not in ("achat", "vente"):
            if p.kind == "od" and p.has(c["tva_recuperable_tous"] + c["tva_facturee"]) and \
                    p.journal not in t["journaux_od_tva_autorises"] and p.has(["6", "7"]):
                out.append(_anom("TVA_OD_ISOLEE", "Moyenne",
                                 f"OD {p.journal} n°{p.piece} mouvemente la TVA et un compte de gestion (6/7) hors journal de TVA",
                                 p, tva=p.sum(c["tva_recuperable_tous"] + c["tva_facturee"])))
            continue
        is_achat = p.kind == "achat"
        sign = Decimal(1) if is_achat else Decimal(-1)  # achats au débit, ventes au crédit
        base_pref = t["prefixes_base_achat"] if is_achat else t["prefixes_base_vente"]
        tva_pref = c["tva_recuperable_tous"] if is_achat else c["tva_facturee"]
        base_lines = [sign * (l.debit - l.credit) for l in p.lines if starts(l.account, base_pref)]
        base = sum(base_lines, ZERO)
        tva = sign * p.sum(tva_pref)
        lib_u = p.libelle.upper()
        is_avoir = any(k in lib_u for k in t["mots_cles_avoir"]) or base < 0

        # 1. Sens incohérent entre base et TVA (avoir mal régularisé)
        if tva != ZERO and base != ZERO and (tva > 0) != (base > 0):
            out.append(_anom("TVA_SENS_INCOHERENT", "Élevée",
                             f"{'Achat' if is_achat else 'Vente'} « {p.libelle} » : base {base} et TVA {tva} de signes opposés",
                             p, base=base, tva=tva))
            continue
        if is_avoir and tva == ZERO and abs(base) > seuil_sans_tva:
            out.append(_anom("TVA_AVOIR_SANS_TVA", "Moyenne",
                             f"Avoir « {p.libelle} » sans régularisation de TVA (base {abs(base)} DH)", p, base=base))
            continue

        # 2. Charges / immobilisations sans TVA
        if tva == ZERO:
            taxable = [l for l in p.lines if starts(l.account, base_pref) and not starts(l.account, t["prefixes_exoneres_achat"])]
            amt = sum((sign * (l.debit - l.credit) for l in taxable), ZERO)
            if is_achat and abs(amt) >= seuil_sans_tva:
                out.append(_anom("TVA_ACHAT_SANS_TVA", "Moyenne",
                                 f"Achat « {p.libelle} » ({amt} DH HT sur {', '.join(sorted({l.account for l in taxable}))}) sans TVA récupérable",
                                 p, base=amt, comptes=sorted({l.account for l in taxable})))
            elif not is_achat and abs(base) >= seuil_sans_tva:
                out.append(_anom("TVA_VENTE_SANS_TVA", "Moyenne",
                                 f"Vente « {p.libelle} » ({base} DH HT) sans TVA facturée — exonération à justifier",
                                 p, base=base))
            continue

        # 3. Cohérence du taux (sauf TVA à l'import : base douanière hors GL)
        if p.journal in t.get("journaux_import_sans_controle_taux", []):
            continue
        rate = match_rate(abs(tva), abs(base), rates, tol_pts)
        if rate is None:
            mixed = explain_mixed(abs(tva), [abs(b) for b in base_lines], rates, tol_dh)
            eff = q(abs(tva) / abs(base) * HUNDRED) if base else None
            if mixed:
                out.append(_anom("TVA_BASE_PARTIELLE", "Faible",
                                 f"« {p.libelle} » : TVA {abs(tva)} = {mixed[0]} % d'une partie de la base seulement (lignes non taxées : {abs(base) - sum(mixed[1])} DH)",
                                 p, base=base, tva=tva, taux_retenu=mixed[0]))
            else:
                nz = sorted(Decimal(str(r)) for r in rates if r)
                if eff is not None and eff > nz[-1] + tol_pts:
                    crit, why = "Élevée", f"supérieur au taux maximum {nz[-1]} %"
                elif eff is not None and eff < nz[0] - tol_pts:
                    crit, why = "Moyenne", "inférieur au plus petit taux : base partiellement non taxable (débours, taxes) ou TVA incomplète"
                else:
                    crit, why = "Moyenne", "entre deux taux légaux : facture multi-taux probable ou erreur de saisie"
                out.append(_anom("TVA_TAUX_INCOHERENT", crit,
                                 f"« {p.libelle} » : taux apparent {eff} % (TVA {abs(tva)} / base {abs(base)}) — {why}",
                                 p, base=base, tva=tva, taux_apparent=eff))

        # 4. Immobilisation avec TVA imputée en TVA sur charges
        if is_achat:
            immo = p.sum(["2"])
            tva_charges = p.sum(c["tva_recuperable_charges"])
            if immo > 0 and tva_charges > 0 and p.sum(c["tva_recuperable_immobilisations"]) == ZERO and \
                    p.sum(["61"]) == ZERO:
                out.append(_anom("TVA_IMMO_SUR_34552", "Moyenne",
                                 f"Immobilisation « {p.libelle} » ({immo} DH) : TVA {tva_charges} DH imputée en 34552 (charges) au lieu de 34551 (immobilisations)",
                                 p, base=immo, tva=tva_charges))
    return out


def control_balances(entries: list[Entry], rules: dict, period_end) -> list[dict]:
    """Soldes inversés en fin de période sur les comptes de TVA."""
    c = rules["tva"]["comptes"]
    bal = defaultdict(lambda: ZERO)
    for e in entries:
        if e.date <= period_end:
            bal[e.account] += e.debit - e.credit
    out = []
    for acc, b in sorted(bal.items()):
        if starts(acc, c["tva_facturee"]) and b > Decimal("1"):
            out.append(_anom("TVA_SOLDE_INVERSE", "Élevée", f"Compte {acc} (TVA facturée) débiteur de {b} DH au {period_end:%d/%m/%Y}",
                             fp=acc, compte=acc, solde=b))
        elif starts(acc, c["tva_recuperable_tous"] + c["credit_tva"]) and b < Decimal("-1"):
            out.append(_anom("TVA_SOLDE_INVERSE", "Élevée", f"Compte {acc} (TVA récupérable / crédit) créditeur de {-b} DH au {period_end:%d/%m/%Y}",
                             fp=acc, compte=acc, solde=b))
        elif starts(acc, c["tva_due"]) and b > Decimal("1"):
            out.append(_anom("TVA_SOLDE_INVERSE", "Moyenne", f"Compte {acc} (TVA due) débiteur de {b} DH", fp=acc, compte=acc, solde=b))
    return out


def control_credit_chain(entries: list[Entry], rules: dict) -> list[dict]:
    """Chaque imputation du crédit de TVA (crédit 3456) doit correspondre à un crédit constitué antérieurement."""
    pref = rules["tva"]["comptes"]["credit_tva"]
    lines = sorted((e for e in entries if starts(e.account, pref)), key=lambda e: (e.date, e.line_no))
    available: list[Decimal] = []
    out = []
    for e in lines:
        if e.debit > 0:
            available.append(e.debit)
        elif e.credit > 0:
            if e.credit in available:
                available.remove(e.credit)
            else:
                out.append(_anom("TVA_CREDIT_REPORT_ECART", "Élevée",
                                 f"Imputation du crédit de TVA de {e.credit} DH le {e.date:%d/%m/%Y} sans constitution correspondante (« {e.libelle} »)",
                                 fp=f"{e.account}|{e.date}|{e.credit}", compte=e.account, montant=e.credit,
                                 date=e.date.isoformat(), lignes=[e.line_no]))
    return out


def monthly_summary(entries: list[Entry], pieces: list[Piece], rules: dict) -> list[dict]:
    c = rules["tva"]["comptes"]
    months = defaultdict(lambda: defaultdict(lambda: ZERO))
    kind_of = {}
    for p in pieces:
        for l in p.lines:
            kind_of[l.line_no] = p.kind
    for e in entries:
        k = kind_of.get(e.line_no)
        if k == "an":
            continue
        m = months[month_key(e.date)]
        if starts(e.account, c["tva_facturee"]):
            if k == "vente":
                m["tva_facturee"] += e.credit - e.debit
            else:
                m["tva_facturee_encaissee_ou_regul"] += e.debit - e.credit
        elif starts(e.account, c["tva_recuperable_tous"]):
            if k == "achat":
                m["tva_recuperable_comptabilisee"] += e.debit - e.credit
            else:
                m["tva_recuperable_deduite_ou_regul"] += e.credit - e.debit
        elif starts(e.account, c["credit_tva"]):
            m["credit_tva_constitue"] += e.debit
            m["credit_tva_impute"] += e.credit
        elif starts(e.account, c["tva_due"]):
            m["tva_due"] += e.credit - e.debit
    return [{"mois": k, **{kk: str(q(v)) for kk, v in sorted(v.items())}} for k, v in sorted(months.items())]


def control_encaissement(pieces: list[Piece], open_supplier_pieces: set[str], payment_dates: dict, rules: dict) -> list[dict]:
    """Régime d'encaissement : TVA déduite (ligne 3455 lettrée avec une OD de TVA) sur facture non réglée,
    ou déduite avant le mois du paiement.

    open_supplier_pieces : clés des pièces d'achat dont la dette fournisseur n'est pas soldée.
    payment_dates : clé pièce achat -> date du dernier règlement.
    """
    if rules["tva"].get("regime_deduction") != "encaissement":
        return []
    c = rules["tva"]["comptes"]
    # index des OD de TVA par (compte, lettrage)
    od_by_letter = defaultdict(list)
    for p in pieces:
        if p.kind == "od_tva":
            for l in p.lines:
                if l.lettrage and starts(l.account, c["tva_recuperable_tous"]) and l.credit > 0:
                    od_by_letter[(l.account, l.lettrage)].append(l)
    out = []
    for p in pieces:
        if p.kind != "achat":
            continue
        for l in p.lines:
            if not (l.lettrage and starts(l.account, c["tva_recuperable_tous"]) and l.debit > 0):
                continue
            ods = od_by_letter.get((l.account, l.lettrage))
            if not ods:
                continue
            ded_date = min(o.date for o in ods)
            if p.key in open_supplier_pieces:
                out.append(_anom("TVA_DEDUITE_NON_REGLEE", "Élevée",
                                 f"TVA {l.debit} DH de « {p.libelle} » déduite le {ded_date:%d/%m/%Y} alors que la facture fournisseur n'est pas réglée",
                                 p, tva=l.debit, date_deduction=ded_date.isoformat()))
            else:
                pay = payment_dates.get(p.key)
                if pay and month_key(ded_date) < month_key(pay):
                    out.append(_anom("TVA_DEDUCTION_ANTICIPEE", "Élevée",
                                     f"TVA de « {p.libelle} » déduite en {month_key(ded_date)} avant le mois de paiement ({month_key(pay)})",
                                     p, tva=l.debit, date_deduction=ded_date.isoformat(), date_paiement=pay.isoformat()))
    return out
