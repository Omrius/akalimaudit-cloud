"""TVA vérifiée : croisement Grand Livre ↔ fichiers de vérification de l'équipe ↔ déclarations EDI (SIMPL-TVA).

Pour chaque période déclarée (mois, ou trimestre pour les sociétés au régime trimestriel) :
1. chaque ligne du relevé des déductions et des encaissements de l'équipe est contrôlée : calcul HT × taux, taux légal,
   ICE, date de paiement dans la période (régime de l'encaissement, art. 95 et 101 CGI), délai d'un an pour déduire,
   paiement en espèces au-delà du plafond (art. 106-II), double déduction, présence de l'écriture au Grand Livre ;
2. les paiements fournisseurs et encaissements clients du Grand Livre de la période qui ne figurent dans aucun relevé
   de l'équipe sont relevés comme oublis ;
3. la TVA est recalculée (« analyse rectifiée ») : relevé de l'équipe − lignes rejetées + oublis, avec report du crédit
   d'une période sur l'autre, puis comparée à la déclaration EDI déposée (à défaut, à celle préparée par l'équipe)
   pour chiffrer la régularisation à prévoir.
Tous les montants sont recalculés en Decimal ; rien n'est estimé.
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from app.core.config import starts
from app.core.dates import month_key
from app.core.money import ZERO, q
from app.ingestion.tva_equipe import months_of, period_bounds

LEGAL = {Decimal(x) for x in ("20", "14", "10", "7", "0")}
LIB = {"DED": "déduction", "ENC": "encaissement"}


def _n(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().upper()
    return re.sub(r"[^A-Z0-9]", "", s)


def _words(s: str) -> set[str]:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().upper()
    return {w for w in re.findall(r"[A-Z0-9]{3,}", s) if w not in {"SARL", "STE", "SOCIETE", "FAC", "FACTURE", "AU", "SA"}}


def _d(v):
    return date.fromisoformat(v) if isinstance(v, str) and v else v


def _plab(p: str) -> str:
    y, k = p.split("-")
    if k.startswith("T"):
        return f"{k[1]}{'er' if k[1] == '1' else 'e'} trimestre {y}"
    mois = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
    return f"{mois[int(k) - 1]} {y}"


def _cash(mode: str) -> bool:
    m = _n(mode)
    return m.startswith("ESP") or "ESPECE" in m or m == "CAISSE"


def _exempt_ice(l: dict) -> bool:
    t = _n(l["tiers"])
    return t.startswith("DOUANE") or "ADII" in t or _n(l["nature"]).startswith("IMPORT")


# ----------------------------------------------------------------- Grand Livre
def _gl_candidates(entries, pieces, rules, sens):
    """Écritures de TVA du Grand Livre susceptibles de correspondre à une ligne de relevé."""
    c = rules["tva"]["comptes"]
    lp = {l.line_no: p for p in pieces for l in p.lines}
    out = []
    for e in entries:
        p = lp.get(e.line_no)
        if p is not None and p.kind == "an":
            continue
        if sens == "DED" and starts(e.account, c["tva_recuperable_tous"]) and e.debit > 0:
            out.append({"id": e.line_no, "date": e.date, "montant": e.debit, "lib": f"{e.libelle} {e.account_label}",
                        "piece": e.piece, "journal": e.journal, "pk": p.key if p else None})
        elif sens == "ENC" and starts(e.account, c["tva_facturee"]) and e.credit > 0:
            out.append({"id": e.line_no, "date": e.date, "montant": e.credit, "lib": f"{e.libelle} {e.account_label}",
                        "piece": e.piece, "journal": e.journal, "pk": p.key if p else None})
    return out


def _payments(rows, pieces, rules, sens):
    """Paiements de factures du Grand Livre (Loi 69-21) : [(date, montant, part de TVA, tiers, pièce, clé de pièce)]."""
    c = rules["tva"]["comptes"]
    lp = {l.line_no: p for p in pieces for l in p.lines}
    out = []
    for r in rows:
        p = lp.get(r["ligne"])
        if not p or p.kind not in ("achat", "vente", "an"):
            continue
        ttc = Decimal(r["ttc"])
        if p.kind == "an":  # facture de l'exercice précédent : TVA inconnue dans ce GL, utile au seul rapprochement
            tva = None
        else:
            tva = p.sum(c["tva_recuperable_tous"]) if sens == "DED" else -p.sum(c["tva_facturee"])
            if tva <= 0:
                continue
        if ttc <= 0:
            continue
        for g in r["reglements"]:
            m = Decimal(g["montant"])
            out.append({"date": date.fromisoformat(g["date"]), "montant": m, "tva": None if tva is None else q(m * tva / ttc), "tiers": r["tiers"],
                        "compte": r["compte"], "piece": r["piece"], "pk": p.key, "libelle": r["libelle"],
                        "tva_facture": tva, "ttc_facture": ttc})
    return out


def _match(lines, cands, pays, tol, window):
    """Appariement 1-1 des lignes de relevé avec le GL : d'abord sur le montant de TVA (écriture 3455 / 4455), sinon sur
    le montant payé (règlement de la facture). Renvoie {indice de ligne: (type, clé de pièce, libellé)}."""
    used, used_pay, out = set(), set(), {}
    order = sorted(range(len(lines)), key=lambda i: (lines[i]["date_reglement"] or "9999", lines[i]["tva"]))
    for i in order:
        l = lines[i]
        tva = Decimal(l["tva"])
        d_ref = _d(l["date_reglement"]) or _d(l["date_facture"])
        d_fac = _d(l["date_facture"]) or d_ref
        if d_ref is None:
            continue
        lo, hi = min(d_fac, d_ref) - timedelta(days=window), max(d_fac, d_ref) + timedelta(days=45)
        w = _words(l["tiers"])
        ttc_l = Decimal(l["ttc"])
        # pièces réglées à la date de paiement déclarée pour ce montant : la facture réellement payée (lettrage), même si
        # l'équipe a cité un autre numéro (échéance de leasing du mois suivant, par ex.)
        paid = {p["pk"] for p in pays if abs((p["date"] - d_ref).days) <= 3 and abs(p["montant"] - ttc_l) <= tol}
        num = _n(l["numero"]).replace(" ", "")
        best = None
        for c in cands:
            if c["id"] in used or abs(c["montant"] - tva) > tol or not (lo <= c["date"] <= hi):
                continue
            num_hit = len(num) >= 3 and num in _n(c["lib"]).replace(" ", "")
            score = (c["pk"] in paid, num_hit, len(w & _words(c["lib"])) > 0, -abs((c["date"] - d_ref).days))
            if best is None or score > best[0]:
                best = (score, c)
        if best:
            used.add(best[1]["id"])
            out[i] = ("ecriture", best[1]["pk"], f"{best[1]['journal']} {best[1]['piece']} du {best[1]['date'].isoformat()}")
            continue
        ttc = Decimal(l["ttc"])
        for k, p in enumerate(pays):
            if k in used_pay or abs(p["montant"] - ttc) > tol or abs((p["date"] - d_ref).days) > 7:
                continue
            used_pay.add(k)
            out[i] = ("reglement", p["pk"], f"règlement du {p['date'].isoformat()} — {p['tiers']} {p['piece']}")
            break
    return out


# ----------------------------------------------------------------- contrôles de ligne
def _check_line(l: dict, per: str, deb: date, fin: date, cfg: dict) -> list[tuple[str, str, str]]:
    """[(code, gravité « rejet » | « justifier », message)]."""
    out = []
    tol = Decimal(str(cfg["tolerance_calcul_dh"]))
    ht, tva, ttc = Decimal(l["ht"]), Decimal(l["tva"]), Decimal(l["ttc"])
    taux = Decimal(l["taux"]) if l.get("taux") not in (None, "", "None") else None
    if taux is not None and taux not in LEGAL:
        out.append(("TVA_EQ_TAUX", "justifier", f"taux {taux} % non légal"))
    # HT + TVA = TTC obligatoire ; une TVA inférieure au taux appliqué au HT est normale quand le HT comprend des débours
    # non taxables (transit, frais de douane) — seule une TVA supérieure au taux est une anomalie.
    if ht and ttc and abs(ht + tva - ttc) > tol and not _exempt_ice(l):
        out.append(("TVA_EQ_CALCUL", "justifier", f"HT {ht} + TVA {tva} ≠ TTC {ttc}"))
    elif taux is not None and ht and tva - q(ht * taux / 100) > tol and not _exempt_ice(l):
        out.append(("TVA_EQ_CALCUL", "justifier", f"TVA {tva} supérieure à {taux} % du HT ({q(ht * taux / 100)}) : taux mal saisi"))
    dr = _d(l["date_reglement"])
    if l["sens"] == "DED":
        if not _exempt_ice(l) and len(l.get("ice") or "") != 15:
            out.append(("TVA_EQ_ICE", "justifier", "ICE du fournisseur absent ou incomplet (15 chiffres)"))
        if dr is None:
            out.append(("TVA_EQ_SANS_PAIEMENT", "justifier", "date de paiement absente"))
        elif dr > fin:
            out.append(("TVA_EQ_ANTICIPEE", "rejet", f"payée le {dr.isoformat()}, après la fin de la période : déductible plus tard"))
        elif dr < deb - timedelta(days=cfg["delai_deduction_mois"] * 31):
            out.append(("TVA_EQ_PRESCRITE", "rejet", f"payée le {dr.isoformat()} : délai d'un an pour déduire dépassé"))
    else:
        if dr is None:
            out.append(("TVA_EQ_SANS_PAIEMENT", "justifier", "date d'encaissement absente"))
        elif not (deb <= dr <= fin):
            out.append(("TVA_EQ_ENC_HORS_PERIODE", "rejet", f"encaissée le {dr.isoformat()}, hors de la période : TVA exigible sur une autre période"))
    return out


# ----------------------------------------------------------------- moteur
def analyse(sources: dict, entries, pieces, fourn_rows, client_rows, decl: dict, rules: dict, start: date, end: date) -> dict:
    """sources : {période: {"equipe": {"lignes": [...], "resume": {...}, "fichiers": [...]}, "edi": {...}}}."""
    cfg = {"tolerance_calcul_dh": 1, "tolerance_rapprochement_dh": 1, "fenetre_jours": 400, "plafond_especes_jour": 5000,
           "delai_deduction_mois": 12, "tolerance_ecart_dh": 50, **rules.get("tva_equipe", {})}
    tol_m = Decimal(str(cfg["tolerance_rapprochement_dh"]))
    tol_e = Decimal(str(cfg["tolerance_ecart_dh"]))
    if not sources:
        return {"periodes": [], "lignes": [], "oublis": [], "anomalies": [], "actif": False}
    gl_by_month = {r["mois"]: r for r in decl.get("mois", [])}
    pays = {"DED": _payments(fourn_rows, pieces, rules, "DED"), "ENC": _payments(client_rows, pieces, rules, "ENC")}
    cands = {s: _gl_candidates(entries, pieces, rules, s) for s in ("DED", "ENC")}
    periods = sorted((p for p in sources if period_bounds(p)[1] >= start and period_bounds(p)[0] <= end),
                     key=lambda p: period_bounds(p)[0])

    # toutes les lignes de l'équipe, toutes périodes confondues (appariement et doublons sur l'ensemble)
    all_lines = []
    for p in periods:
        for l in (sources[p].get("equipe") or {}).get("lignes", []):
            all_lines.append({**l, "periode": p})
    matched = {}
    for s in ("DED", "ENC"):
        idx = [i for i, l in enumerate(all_lines) if l["sens"] == s]
        m = _match([all_lines[i] for i in idx], cands[s], pays[s], tol_m, cfg["fenetre_jours"])
        for k, v in m.items():
            matched[idx[k]] = v
    used_pieces = {s: {v[1] for i, v in matched.items() if all_lines[i]["sens"] == s and v[1]} for s in ("DED", "ENC")}

    seen, cash_day = {}, defaultdict(lambda: ZERO)
    for l in all_lines:
        if l["sens"] == "DED" and _cash(l["mode"]) and l["date_reglement"]:
            cash_day[(_n(l["tiers"]), l["date_reglement"])] += Decimal(l["ttc"])
    anomalies, lignes, oublis, out = [], [], [], []
    credit = Decimal(str(decl.get("credit_ouverture") or 0))
    credit = max(credit, ZERO)
    for p in periods:
        deb, fin = period_bounds(p)
        src = sources[p]
        eq, edi = src.get("equipe") or {}, src.get("edi") or {}
        tot = {k: ZERO for k in ("ded_eq", "ded_rej", "ded_just", "ded_oubli", "enc_eq", "enc_rej", "enc_just", "enc_oubli")}
        nrej = njust = 0
        groups = defaultdict(list)
        for i, l in enumerate(all_lines):
            if l["periode"] != p:
                continue
            s = l["sens"]
            k = "ded" if s == "DED" else "enc"
            tva = Decimal(l["tva"])
            tot[f"{k}_eq"] += tva
            motifs = _check_line(l, p, deb, fin, cfg)
            key = (s, _n(l["tiers"]), _n(l["numero"]), l["ttc"], l["tva"], l["date_facture"], l["date_reglement"])
            generic = len(_n(l["numero"])) < 3 or _n(l["numero"]).startswith(("RELEVE", "PACKAGE", "FRAIS"))  # frais bancaires répétitifs
            if not generic and key in seen and seen[key] != (p, l.get("onglet"), l.get("ligne")):
                motifs.append(("TVA_EQ_DOUBLON", "rejet", f"déjà déclarée ({_plab(seen[key][0])})"))
            else:
                seen.setdefault(key, (p, l.get("onglet"), l.get("ligne")))
            if s == "DED" and _cash(l["mode"]) and cash_day[(_n(l["tiers"]), l["date_reglement"])] > Decimal(str(cfg["plafond_especes_jour"])):
                motifs.append(("TVA_EQ_ESPECES", "rejet", f"payée en espèces : plus de {cfg['plafond_especes_jour']} DH le même jour au même fournisseur"))
            m = matched.get(i)
            if m is None:
                motifs.append(("TVA_EQ_SANS_ECRITURE", "justifier", "aucune écriture de TVA correspondante au Grand Livre"))
            statut = "Rejetée" if any(g == "rejet" for _, g, _ in motifs) else "À justifier" if motifs else "Retenue"
            if statut == "Rejetée":
                tot[f"{k}_rej"] += tva
                nrej += 1
            elif statut == "À justifier":
                tot[f"{k}_just"] += tva
                njust += 1
            row = {**{kk: l[kk] for kk in ("sens", "numero", "date_facture", "tiers", "ice", "nature", "ht", "taux", "tva",
                                           "ttc", "mode", "date_reglement", "onglet", "ligne", "fichier")},
                   "periode": p, "statut": statut, "motifs": [m_ for _, _, m_ in motifs], "codes": [c_ for c_, _, _ in motifs],
                   "gl": m[2] if m else None}
            lignes.append(row)
            for c_, g, msg in motifs:
                if g == "rejet":
                    anomalies.append({"code": c_, "categorie": "TVA", "criticite": "Élevée",
                                      "message": f"{_plab(p)} : {LIB[s]} {l['tiers']} {l['numero']} ({tva} DH de TVA) — {msg}",
                                      "fingerprint": f"{c_}|{p}|{_n(l['tiers'])}|{_n(l['numero'])}|{l['tva']}",
                                      "details": {"periode": p, "tiers": l["tiers"], "facture": l["numero"], "tva": l["tva"]}})
                else:
                    groups[c_].append(f"{l['tiers']} {l['numero']} ({tva} DH)")
        for c_, items in groups.items():
            anomalies.append({"code": c_, "categorie": "TVA", "criticite": "Moyenne" if c_ == "TVA_EQ_SANS_ECRITURE" else "Faible",
                              "message": f"{_plab(p)} : {len(items)} ligne(s) à justifier — " + " ; ".join(items[:6]) + (" …" if len(items) > 6 else ""),
                              "fingerprint": f"{c_}|{p}", "details": {"periode": p, "nb": len(items)}})
        # oublis : paiements / encaissements du GL de la période absents de tous les relevés de l'équipe
        for s, k in (("DED", "ded"), ("ENC", "enc")):
            if s == "ENC" and not any(l["sens"] == "ENC" for l in all_lines):
                continue
            for py in pays[s]:
                if py["tva"] is None or not (deb <= py["date"] <= fin) or py["pk"] in used_pieces[s] or py["tva"] <= tol_m:
                    continue
                tot[f"{k}_oubli"] += py["tva"]
                o = {"periode": p, "sens": s, "date": py["date"].isoformat(), "tiers": py["tiers"], "compte": py["compte"],
                     "piece": py["piece"], "libelle": py["libelle"], "montant_paye": str(py["montant"]), "tva": str(py["tva"])}
                oublis.append(o)
                code = "TVA_EQ_OUBLI" if s == "DED" else "TVA_EQ_ENC_OUBLI"
                anomalies.append({"code": code, "categorie": "TVA", "criticite": "Moyenne" if s == "DED" else "Élevée",
                                  "message": f"{_plab(p)} : {'paiement' if s == 'DED' else 'encaissement'} du {py['date'].isoformat()} — {py['tiers']} « {py['libelle']} » "
                                             f"({py['montant']} DH, dont {py['tva']} DH de TVA) absent du relevé de l'équipe",
                                  "fingerprint": f"{code}|{p}|{py['compte']}|{py['piece']}|{py['date'].isoformat()}|{py['montant']}",
                                  "details": o})
        # totaux imprimés de l'équipe
        res = eq.get("resume") or {}
        for side, k, lab in (("total_ded_imprime", "ded_eq", "déductions"), ("total_enc_imprime", "enc_eq", "encaissements")):
            v = res.get(side)
            if v not in (None, "None") and abs(Decimal(v) - tot[k]) > Decimal("1") and not eq.get("complement_only"):
                anomalies.append({"code": "TVA_EQ_TOTAL_IMPRIME", "categorie": "TVA", "criticite": "Moyenne",
                                  "message": f"{_plab(p)} : le total des {lab} affiché dans le fichier de l'équipe ({Decimal(v)} DH) ne correspond pas à la somme des lignes ({q(tot[k])} DH)",
                                  "fingerprint": f"TVA_EQ_TOTAL|{p}|{side}", "details": {"periode": p, "affiche": v, "lignes": str(q(tot[k]))}})
        # Grand Livre (reconstitution mensuelle, agrégée sur le trimestre)
        ms = months_of(p)
        gl_ex = sum((Decimal(gl_by_month[m]["tva_exigible"]) for m in ms if m in gl_by_month), ZERO)
        gl_de = sum((Decimal(gl_by_month[m]["tva_deductible"]) for m in ms if m in gl_by_month), ZERO)
        ded_r = tot["ded_eq"] - tot["ded_rej"] + tot["ded_oubli"]
        enc_r = tot["enc_eq"] - tot["enc_rej"] + tot["enc_oubli"]
        cred_ant = Decimal(str(edi["credit_anterieur"])) if edi.get("credit_anterieur") not in (None, "") else credit
        net = enc_r - ded_r - cred_ant
        due_r, cred_r = (net, ZERO) if net > 0 else (ZERO, -net)
        # déclaration déposée (EDI) ou, à défaut, déclaration préparée par l'équipe
        if edi.get("tva_due") not in (None, "") or edi.get("credit") not in (None, ""):
            ref, ref_src = (Decimal(str(edi.get("tva_due") or 0)), Decimal(str(edi.get("credit") or 0))), "EDI"
        else:
            n0 = tot["enc_eq"] - tot["ded_eq"] - cred_ant
            ref, ref_src = ((n0, ZERO) if n0 > 0 else (ZERO, -n0)), "équipe"
        regul = (due_r - ref[0]) - (cred_r - ref[1])
        if abs(regul) > tol_e:
            anomalies.append({"code": "TVA_RECTIF_REGUL", "categorie": "TVA", "criticite": "Élevée",
                              "message": f"{_plab(p)} : TVA rectifiée {'due ' + str(q(due_r)) if due_r else 'crédit ' + str(q(cred_r))} DH ; déclaration ({ref_src}) "
                                         f"{'due ' + str(q(ref[0])) if ref[0] else 'crédit ' + str(q(ref[1]))} DH — {'complément à payer' if regul > 0 else 'TVA payée en trop ou crédit sous-évalué'} : {q(abs(regul))} DH",
                              "fingerprint": f"TVA_RECTIF|{p}", "details": {"periode": p, "regularisation": str(q(regul)), "reference": ref_src}})
        if edi:
            for lab, a, b in (("TVA exigible", edi.get("tva_exigible"), tot["enc_eq"]), ("TVA déductible", edi.get("tva_deductible"), tot["ded_eq"])):
                if a not in (None, "") and eq and abs(Decimal(str(a)) - b) > tol_e:
                    anomalies.append({"code": "TVA_EDI_ECART_EQUIPE", "categorie": "TVA", "criticite": "Élevée",
                                      "message": f"{_plab(p)} : {lab} déclarée par EDI {Decimal(str(a))} DH ≠ fichier de l'équipe {q(b)} DH",
                                      "fingerprint": f"TVA_EDI_EQ|{p}|{lab}", "details": {"periode": p}})
            edi_l = edi.get("lignes") or []
            if edi_l and eq:
                kk = lambda l: (_n(l["numero"]), q(Decimal(l["tva"])))  # noqa: E731
                ek = {kk(l) for l in edi_l}
                tk = {kk(l) for l in all_lines if l["periode"] == p and l["sens"] == "DED"}
                miss_edi = [l for l in all_lines if l["periode"] == p and l["sens"] == "DED" and kk(l) not in ek]
                miss_eq = [l for l in edi_l if kk(l) not in tk]
                if miss_edi:
                    anomalies.append({"code": "TVA_EDI_LIGNE_ABSENTE", "categorie": "TVA", "criticite": "Élevée",
                                      "message": f"{_plab(p)} : {len(miss_edi)} déduction(s) du fichier de l'équipe absente(s) du relevé EDI déposé — "
                                                 + " ; ".join(f"{l['tiers']} {l['numero']} ({l['tva']} DH)" for l in miss_edi[:5]),
                                      "fingerprint": f"TVA_EDI_ABS|{p}", "details": {"periode": p, "nb": len(miss_edi)}})
                if miss_eq:
                    anomalies.append({"code": "TVA_EDI_LIGNE_EN_PLUS", "categorie": "TVA", "criticite": "Élevée",
                                      "message": f"{_plab(p)} : {len(miss_eq)} déduction(s) déclarée(s) par EDI sans ligne dans le fichier de l'équipe — "
                                                 + " ; ".join(f"{l['tiers']} {l['numero']} ({l['tva']} DH)" for l in miss_eq[:5]),
                                      "fingerprint": f"TVA_EDI_PLUS|{p}", "details": {"periode": p, "nb": len(miss_eq)}})
        if eq and gl_by_month and any(m in gl_by_month for m in ms):
            for lab, a, b in (("déductible", tot["ded_eq"], gl_de), ("exigible", tot["enc_eq"], gl_ex)):
                if abs(a - b) > max(tol_e, Decimal("0.05") * max(a, b)):
                    anomalies.append({"code": "TVA_EQ_ECART_GL", "categorie": "TVA", "criticite": "Moyenne",
                                      "message": f"{_plab(p)} : TVA {lab} du fichier de l'équipe {q(a)} DH ; reconstituée depuis le Grand Livre {q(b)} DH (écart {q(a - b)} DH)",
                                      "fingerprint": f"TVA_EQ_GL|{p}|{lab}", "details": {"periode": p}})
        credit = cred_r
        out.append({
            "periode": p, "libelle": _plab(p), "debut": deb.isoformat(), "fin": fin.isoformat(),
            "fichiers": eq.get("fichiers", []), "edi_fichiers": edi.get("fichiers", []),
            "gl": {"exigible": str(q(gl_ex)), "deductible": str(q(gl_de))},
            "equipe": {"exigible": str(q(tot["enc_eq"])), "deductible": str(q(tot["ded_eq"]))},
            "edi": {k: (None if edi.get(k) in (None, "") else str(edi.get(k))) for k in ("tva_exigible", "tva_deductible", "credit_anterieur", "tva_due", "credit")} if edi else None,
            "rejets": {"exigible": str(q(tot["enc_rej"])), "deductible": str(q(tot["ded_rej"])), "nb": nrej},
            "a_justifier": {"exigible": str(q(tot["enc_just"])), "deductible": str(q(tot["ded_just"])), "nb": njust},
            "oublis": {"exigible": str(q(tot["enc_oubli"])), "deductible": str(q(tot["ded_oubli"]))},
            "rectifie": {"exigible": str(q(enc_r)), "deductible": str(q(ded_r)), "credit_anterieur": str(q(cred_ant)),
                         "tva_due": str(q(due_r)), "credit": str(q(cred_r))},
            "reference": {"source": ref_src, "tva_due": str(q(ref[0])), "credit": str(q(ref[1]))},
            "regularisation": str(q(regul)),
            "statut": "Conforme" if abs(regul) <= tol_e and not nrej else "À régulariser" if abs(regul) > tol_e else "À revoir",
        })
    # périodes avec de la TVA au GL mais sans fichier de l'équipe (entre la première et la dernière période vérifiée)
    if periods:
        first, last = period_bounds(periods[0])[0], period_bounds(periods[-1])[1]
        covered = {m for p in periods for m in months_of(p)}
        for mk, r in sorted(gl_by_month.items()):
            d0 = date.fromisoformat(mk + "-01")
            if first <= d0 <= last and mk not in covered and (Decimal(r["tva_exigible"]) or Decimal(r["tva_deductible"])):
                anomalies.append({"code": "TVA_EQ_PERIODE_MANQUANTE", "categorie": "TVA", "criticite": "Moyenne",
                                  "message": f"{_plab(mk)} : TVA au Grand Livre (exigible {r['tva_exigible']} DH, déductible {r['tva_deductible']} DH) mais aucun fichier de vérification de l'équipe",
                                  "fingerprint": f"TVA_EQ_MANQ|{mk}", "details": {"mois": mk}})
    tot_regul = sum((Decimal(r["regularisation"]) for r in out), ZERO)
    return {"actif": True, "periodes": out, "lignes": lignes, "oublis": oublis, "anomalies": anomalies,
            "synthese": {"periodes": len(out), "lignes": len(lignes),
                         "rejetees": sum(1 for l in lignes if l["statut"] == "Rejetée"),
                         "a_justifier": sum(1 for l in lignes if l["statut"] == "À justifier"),
                         "oublis": len(oublis), "regularisation_totale": str(q(tot_regul)),
                         "a_regulariser": sum(1 for r in out if r["statut"] == "À régulariser")}}
