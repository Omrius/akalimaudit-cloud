"""Rapprochement bancaire relevé ↔ compte 514x et génération du brouillard de pré-comptabilisation."""
from __future__ import annotations

import re
from collections import Counter
from datetime import date
from decimal import Decimal

from app.core.config import starts
from app.core.money import ZERO, q
from app.ingestion.models import BankLine, Entry

TOKEN_RE = re.compile(r"[A-Z0-9]{4,}")


def _tokens(s: str) -> set[str]:
    return {t for t in TOKEN_RE.findall(s.upper()) if any(c.isdigit() for c in t) and len(t) >= 5}


def reconcile(bank: list[BankLine], gl: list[Entry], rules: dict) -> dict:
    cfg = rules["banque"]["rapprochement"]
    w_sure, w_prob = cfg["fenetre_certain_jours"], cfg["fenetre_probable_jours"]
    tol = Decimal(str(cfg["tolerance_montant_dh"]))
    gl = sorted(gl, key=lambda e: (e.date, e.line_no))
    used_gl: set[int] = set()
    matches = []
    # passe 1 : certain ; passe 2 : probable
    status = {}
    for pass_no, window in ((1, w_sure), (2, w_prob)):
        for b in bank:
            if b.line_no in status:
                continue
            cands = [e for e in gl if e.line_no not in used_gl and abs((e.debit - e.credit) - b.amount) <= tol
                     and abs((e.date - b.date_operation).days) <= window]
            if not cands:
                continue
            btok = _tokens(b.libelle + " " + b.reference)
            ref_hit = [e for e in cands if btok & _tokens(e.libelle + " " + e.piece)]
            pick = (ref_hit or sorted(cands, key=lambda e: abs((e.date - b.date_operation).days)))[0]
            sure = pass_no == 1 and (len(cands) == 1 or bool(ref_hit))
            status[b.line_no] = "Rapproché certain" if sure else "Rapproché probable à vérifier"
            used_gl.add(pick.line_no)
            matches.append({"banque_ligne": b.line_no, "gl_ligne": pick.line_no, "statut": status[b.line_no],
                            "date_banque": b.date_operation.isoformat(), "date_gl": pick.date.isoformat(),
                            "montant": str(b.amount), "libelle_banque": b.libelle, "libelle_gl": pick.libelle,
                            "ecart_jours": (pick.date - b.date_operation).days})
    bank_rows = [{**b.to_dict(), "montant": str(b.amount), "statut": status.get(b.line_no, "Non lettré / Manquant en comptabilité")} for b in bank]
    gl_unmatched = [{**e.to_dict(), "montant": str(e.debit - e.credit), "statut": "Non rapproché (absent du relevé)"}
                    for e in gl if e.line_no not in used_gl and (not bank or (min(b.date_operation for b in bank) <= e.date <= max(b.date_operation for b in bank)))]

    end = max((b.date_operation for b in bank), default=None)
    bank_end = None
    if bank:
        with_solde = [b for b in bank if b.solde is not None]
        bank_end = with_solde[-1].solde if with_solde else None
    gl_end = q(sum((e.debit - e.credit for e in gl if end is None or e.date <= end), ZERO))
    unm_bank = q(sum((b.amount for b in bank if b.line_no not in status), ZERO))
    unm_gl = q(sum((Decimal(r["montant"]) for r in gl_unmatched), ZERO))
    residual = None if bank_end is None else q((bank_end - unm_bank) - (gl_end - unm_gl))
    n = len(bank)
    n_ok = sum(1 for s in status.values() if s == "Rapproché certain")
    n_prob = sum(1 for s in status.values() if s != "Rapproché certain")
    return {
        "matches": matches, "bank_rows": bank_rows, "gl_unmatched": gl_unmatched,
        "summary": {
            "date_arrete": end.isoformat() if end else None,
            "solde_releve": None if bank_end is None else str(bank_end),
            "solde_gl": str(gl_end),
            "ecart_brut": None if bank_end is None else str(q(bank_end - gl_end)),
            "operations_banque_non_comptabilisees": str(unm_bank),
            "ecritures_gl_absentes_du_releve": str(unm_gl),
            "ecart_residuel_inexplique": None if residual is None else str(residual),
            "nb_lignes_releve": n, "nb_certain": n_ok, "nb_probable": n_prob, "nb_non_rapproche": n - n_ok - n_prob,
            "taux_rapprochement": round((n_ok + 0.5 * n_prob) / n * 100, 1) if n else None,
        },
    }


def build_draft(recon: dict, bank: list[BankLine], bank_account: str, journal: str, rules: dict,
                recurring: list[dict] | None = None, open_items: list[dict] | None = None,
                tiers_names: dict | None = None) -> list[dict]:
    """Propose des écritures pour les opérations bancaires non comptabilisées. Rien n'est définitif."""
    unmatched = {r["line_no"] for r in recon["bank_rows"] if r["statut"].startswith("Non")}
    regs = [{**r, "_src": "règle récurrente"} for r in (recurring or [])] + \
           [{**r, "_src": "règle standard"} for r in rules["banque"]["regles_brouillard"]]
    drafts = []
    for b in bank:
        if b.line_no not in unmatched:
            continue
        lib = b.libelle.upper()
        proposal = None
        for r in regs:
            if re.search(r["motif"], lib, re.I):
                proposal = (r["compte"], r.get("libelle") or b.libelle, float(r.get("confiance", 0.7)),
                            f"Motif « {r['motif']} » ({r['_src']})", r.get("taux_tva"), r.get("compte_tva"), "")
                break
        if proposal is None and b.credit > 0 and open_items and tiers_names:
            proposal = _match_customer(b, open_items, tiers_names)
        if proposal is None and b.debit > 0 and open_items and tiers_names:
            proposal = _match_customer(b, open_items, tiers_names, supplier=True)
        if proposal is None:
            proposal = ("47100000", "Opération à identifier — " + b.libelle, 0.2, "Aucune règle : compte d'attente 4710", None, None, "")
        acc, label, conf, why, taux, acc_tva, letter = proposal
        amt = b.debit if b.debit > 0 else b.credit
        lines = []
        if b.debit > 0:  # sortie : charge / fournisseur au débit, banque au crédit
            if taux:
                ht = q(amt / (1 + Decimal(str(taux)) / 100))
                lines.append({"compte": acc, "debit": str(ht), "credit": "0.00"})
                lines.append({"compte": acc_tva, "debit": str(q(amt - ht)), "credit": "0.00"})
            else:
                lines.append({"compte": acc, "debit": str(amt), "credit": "0.00"})
            lines.append({"compte": bank_account, "debit": "0.00", "credit": str(amt)})
        else:
            lines.append({"compte": bank_account, "debit": str(amt), "credit": "0.00"})
            lines.append({"compte": acc, "debit": "0.00", "credit": str(amt)})
        drafts.append({
            "fingerprint": f"DRAFT|{bank_account}|{b.date_operation}|{b.amount}|{b.libelle[:40]}",
            "date": b.date_operation.isoformat(), "journal": journal, "libelle": label[:69],
            "banque_ligne": b.line_no, "montant": str(amt), "lignes": lines,
            "confiance": round(conf, 2), "justification": why, "lettrage_propose": letter,
        })
    return drafts


def _match_customer(b: BankLine, open_items: list[dict], names: dict, supplier: bool = False):
    lib = set(re.findall(r"[A-Z][A-Z0-9&'\-]{2,}", b.libelle.upper()))
    amt = b.debit if supplier else b.credit
    pref = "4411" if supplier else "3421"
    best = None
    for it in open_items:
        if not it["compte"].startswith(pref) or Decimal(it["reste"]) <= 0:
            continue
        nm = set(names.get(it["compte"], []))
        hit = bool(nm & lib)
        same = abs(Decimal(it["reste"]) - amt) <= Decimal("0.01")
        score = (0.5 if hit else 0) + (0.35 if same else 0)
        if score >= 0.5 and (best is None or score > best[0]):
            best = (score, it)
    if not best:
        return None
    it = best[1]
    kind = "Règlement fournisseur" if supplier else "Encaissement client"
    return (it["compte"], f"{kind} {it['tiers']} — {it['libelle']}", best[0] + 0.1,
            f"Nom du tiers reconnu dans le libellé{' et montant = reste dû' if best[0] > 0.5 else ''}", None, None,
            f"Lettrer avec ligne GL {it['ligne']}")


def recurring_candidates(gl: list[Entry]) -> list[dict]:
    """Libellés bancaires récurrents (≥3 occurrences) => suggestions de règles récurrentes."""
    cnt = Counter(re.sub(r"[\d/.\-]+", "", e.libelle.upper()).strip() for e in gl)
    return [{"motif": k, "occurrences": n} for k, n in cnt.most_common(30) if n >= 3 and len(k) >= 4]
