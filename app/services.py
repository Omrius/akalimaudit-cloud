"""Services applicatifs : import, analyse, persistance des résultats et workflow."""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from app.core.config import load_rules, rules_hash
from app.core.dates import parse_date
from app.engines.analysis import run_analysis
from app.ingestion.bank import parse_bank
from app.ingestion.models import BankLine, Entry
from app.ingestion.sage_gl import entity_from_filename, parse_gl
from app.storage.db import audit, now, row, store_raw

GL_EXT = {".txt", ".csv", ".xlsx", ".xls", ".xlsm"}


def excluded_codes(rules: dict | None = None) -> set[str]:
    rules = rules or load_rules()
    return {c.strip().upper() for c in rules.get("reporting", {}).get("entites_exclues", [])}


def _d(s):
    return date.fromisoformat(s) if s else None


def ensure_entity(con, code: str, user=None) -> int:
    r = con.execute("SELECT id FROM entities WHERE code=?", (code,)).fetchone()
    if r:
        return r["id"]
    cur = con.execute("INSERT INTO entities(code,nom,created) VALUES(?,?,?)", (code, code, now()))
    audit(con, user, "CREATION_ENTITE", "entity", cur.lastrowid, cur.lastrowid, after={"code": code})
    return cur.lastrowid


def import_gl(con, filename: str, data: bytes, user, entity_code: str | None = None, mapping: dict | None = None) -> dict:
    entries, rep = parse_gl(filename, data, mapping)
    if not entries:
        raise ValueError("Aucune écriture reconnue dans le fichier")
    code = (entity_code or entity_from_filename(filename)).upper()
    # société déjà connue sous un nom proche (ARITENIUM BTP → ARTITENIUM, CHEFCH& CO → CHEFCH&CO)
    known = [r["code"] for r in con.execute("SELECT code FROM entities")]
    if code not in known:
        code = (match_entity(code + ".x", known) or match_entity(filename, known) or code).upper()
    if code in excluded_codes():
        raise ValueError(f"{code} est exclue du reporting (Paramètres > reporting.entites_exclues)")
    eid = ensure_entity(con, code, user)
    sha, path = store_raw(data, filename, con)
    dup = con.execute("SELECT id FROM imports WHERE entity_id=? AND sha256=? AND actif=1", (eid, sha)).fetchone()
    if dup:
        return {"entity_id": eid, "import_id": dup["id"], "doublon": True, "message": "Fichier identique déjà importé (hash SHA-256)"}
    con.execute("UPDATE imports SET actif=0 WHERE entity_id=? AND kind='gl'", (eid,))
    rep_d = {**rep.__dict__}
    cur = con.execute("INSERT INTO imports(entity_id,kind,filename,sha256,size,stored_path,imported_at,user_id,report_json) "
                      "VALUES(?,?,?,?,?,?,?,?,?)",
                      (eid, "gl", filename, sha, len(data), path, now(), user and user["id"], json.dumps(rep_d, default=str, ensure_ascii=False)))
    iid = cur.lastrowid
    con.executemany("INSERT INTO entries VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    [(iid, e.line_no, e.account, e.date.isoformat(), e.journal, e.piece, e.libelle, e.lettrage,
                      str(e.debit), str(e.credit), e.date_piece and e.date_piece.isoformat(),
                      e.date_echeance and e.date_echeance.isoformat(), e.account_label) for e in entries])
    audit(con, user, "IMPORT_GL", "import", iid, eid, after={"fichier": filename, "sha256": sha, "lignes": len(entries),
                                                            "profil": rep.mapping.get("_profil"), "ignorées": rep.skipped})
    # dossier par défaut : exercice en cours jusqu'à la dernière écriture
    dmin, dmax = min(e.date for e in entries), max(e.date for e in entries)
    label = f"Exercice {dmax.year}"
    d = con.execute("SELECT id FROM dossiers WHERE entity_id=? AND label=?", (eid, label)).fetchone()
    if d:
        con.execute("UPDATE dossiers SET end=? WHERE id=? AND end<?", (dmax.isoformat(), d["id"], dmax.isoformat()))
        did = d["id"]
    else:
        did = create_dossier(con, eid, label, date(dmax.year, 1, 1).isoformat(), dmax.isoformat(), user)
    set_step(con, did, 1, "Terminé", "GL importé : " + filename, None)
    return {"entity_id": eid, "import_id": iid, "dossier_id": did, "lignes": len(entries), "rapport": rep_d}


def _same_statement(con, entity_id: int, account, lines) -> bool:
    """Même relevé déjà importé sous un autre format (PDF puis Excel converti, par ex.) : mêmes dates et mêmes totaux."""
    key = (lines[0].date_operation.isoformat(), lines[-1].date_operation.isoformat(),
           sum((l.debit for l in lines), Decimal(0)), sum((l.credit for l in lines), Decimal(0)), len(lines))
    for imp in con.execute("SELECT id, bank_account FROM imports WHERE entity_id=? AND kind='bank' AND actif=1", (entity_id,)):
        rows = con.execute("SELECT date_operation, debit, credit FROM bank_lines WHERE import_id=? ORDER BY line_no", (imp["id"],)).fetchall()
        if rows and (rows[0]["date_operation"], rows[-1]["date_operation"], sum((Decimal(r["debit"]) for r in rows), Decimal(0)),
                     sum((Decimal(r["credit"]) for r in rows), Decimal(0)), len(rows)) == key:
            return True
    return False


def guess_bank_account(con, entity_id: int, lines, default: str | None, rib: str | None = None) -> str | None:
    """Compte 514x du Grand Livre auquel rattacher un relevé : celui dont les mouvements du ou des mois couverts
    correspondent le mieux aux encaissements / décaissements du relevé. À défaut : compte déjà associé au même RIB, puis
    compte de banque principal du dossier."""
    from app.core.config import load_rules
    if rib:
        for imp in con.execute("SELECT bank_account, report_json FROM imports WHERE entity_id=? AND kind='bank' AND actif=1 ORDER BY id DESC",
                               (entity_id,)):
            try:
                if json.loads(imp["report_json"] or "{}").get("mapping", {}).get("rib") == rib and imp["bank_account"]:
                    return imp["bank_account"]
            except ValueError:
                pass
    pref = tuple(load_rules()["banque"].get("prefixes_releve", ["5141", "5143", "5146"]))
    imp = con.execute("SELECT id FROM imports WHERE entity_id=? AND kind='gl' AND actif=1 ORDER BY id DESC LIMIT 1", (entity_id,)).fetchone()
    if not imp or not lines:
        return default
    months = sorted({l.date_operation.strftime("%Y-%m") for l in lines})
    b_in = sum((l.credit for l in lines), Decimal(0))
    b_out = sum((l.debit for l in lines), Decimal(0))
    gl: dict[str, list[Decimal]] = {}
    for r in con.execute("SELECT account, date, debit, credit FROM entries WHERE import_id=?", (imp["id"],)):
        acc = str(r["account"])
        if acc.startswith(pref) and str(r["date"])[:7] in months:
            t = gl.setdefault(acc, [Decimal(0), Decimal(0)])
            t[0] += Decimal(str(r["debit"]))
            t[1] += Decimal(str(r["credit"]))
    if not gl:
        return default
    best = min(gl, key=lambda a: (abs(gl[a][0] - b_in) + abs(gl[a][1] - b_out), a != default))
    score = abs(gl[best][0] - b_in) + abs(gl[best][1] - b_out)
    return best if score <= max(Decimal("0.2") * (b_in + b_out), Decimal(1)) else default


def _bank_key(imp) -> str:
    from app.ingestion.releve_ocr import bank_hint
    try:
        m = json.loads(imp["report_json"] or "{}").get("mapping", {})
    except ValueError:
        m = {}
    return bank_hint(imp["filename"]) or m.get("banque") or m.get("rib") or "?"


def _bank_quality(imp) -> int:
    """Fiabilité d'un relevé importé : export ou PDF texte de la banque (3) > conversion OCR contrôlée (2) > OCR à vérifier (1)."""
    try:
        st = json.loads(imp["report_json"] or "{}").get("mapping", {}).get("statut_conversion")
    except ValueError:
        st = None
    return 3 if not st else 2 if st == "Contrôlé" else 1


def dedupe_bank_imports(con, entity_id: int) -> int:
    """Un seul relevé actif par société, banque et mois : quand le même mois arrive deux fois (PDF de la banque et
    conversion OCR, dossier TVA et dossier des relevés…), la version la plus fiable est gardée, l'autre désactivée."""
    imps = con.execute("SELECT id, filename, report_json FROM imports WHERE entity_id=? AND kind='bank' AND actif=1 ORDER BY id",
                       (entity_id,)).fetchall()
    groups: dict = {}
    for imp in imps:
        ms = tuple(sorted({str(r["date_operation"])[:7] for r in con.execute(
            "SELECT date_operation FROM bank_lines WHERE import_id=?", (imp["id"],))}))
        if ms:
            groups.setdefault((_bank_key(imp), ms), []).append(imp)
    n = 0
    for (_, ms), lst in groups.items():
        if len(lst) < 2:
            continue
        keep = max(lst, key=lambda i: (_bank_quality(i), i["id"]))
        for i in lst:
            if i["id"] != keep["id"]:
                con.execute("UPDATE imports SET actif=0 WHERE id=?", (i["id"],))
                audit(con, None, "RELEVE_REMPLACE", "import", i["id"], entity_id,
                      after={"fichier": i["filename"], "remplace_par": keep["filename"], "mois": list(ms)})
                n += 1
    return n


def reassign_bank_accounts(con, entity_id: int) -> dict:
    """Rattache chaque banque (BMCE, Attijariwafa, Al Barid…) d'une société à un compte 514x distinct du Grand Livre :
    l'affectation retenue est celle qui minimise, sur tous les mois couverts, l'écart entre les mouvements du relevé et
    ceux du compte. Une banque = un compte, deux banques ne partagent jamais le même compte."""
    from itertools import permutations
    pref = tuple(load_rules()["banque"].get("prefixes_releve", ["5141", "5143", "5146"]))
    gl_imp = con.execute("SELECT id FROM imports WHERE entity_id=? AND kind='gl' AND actif=1 ORDER BY id DESC LIMIT 1", (entity_id,)).fetchone()
    imps = con.execute("SELECT id, filename, report_json, bank_account FROM imports WHERE entity_id=? AND kind='bank' AND actif=1",
                       (entity_id,)).fetchall()
    if not gl_imp or not imps:
        return {}
    groups: dict[str, dict] = {}
    for imp in imps:
        g = groups.setdefault(_bank_key(imp), {"ids": [], "mois": {}})
        g["ids"].append(imp["id"])
        for r in con.execute("SELECT date_operation, debit, credit FROM bank_lines WHERE import_id=?", (imp["id"],)):
            t = g["mois"].setdefault(str(r["date_operation"])[:7], [Decimal(0), Decimal(0)])
            t[0] += Decimal(r["credit"])
            t[1] += Decimal(r["debit"])
    gl: dict[str, dict] = {}
    for r in con.execute("SELECT account, date, debit, credit FROM entries WHERE import_id=?", (gl_imp["id"],)):
        acc = str(r["account"])
        if acc.startswith(pref):
            t = gl.setdefault(acc, {}).setdefault(str(r["date"])[:7], [Decimal(0), Decimal(0)])
            t[0] += Decimal(str(r["debit"]))
            t[1] += Decimal(str(r["credit"]))
    if not gl:
        return {}

    def score(g, acc):
        a = gl.get(acc, {})
        return sum((abs(a.get(m, [0, 0])[0] - v[0]) + abs(a.get(m, [0, 0])[1] - v[1]) for m, v in g["mois"].items()), Decimal(0))

    keys, accs = sorted(groups), sorted(gl)
    if len(keys) > len(accs) or len(keys) > 6:
        return {}
    best = min(permutations(accs, len(keys)), key=lambda p: sum(score(groups[k], a) for k, a in zip(keys, p)))
    out = {}
    for k, acc in zip(keys, best):
        out[k] = acc
        for iid in groups[k]["ids"]:
            con.execute("UPDATE imports SET bank_account=? WHERE id=?", (acc, iid))
    return out


def import_bank(con, entity_id: int, filename: str, data: bytes, user, bank_account: str | None, mapping=None,
                parsed=None) -> dict:
    lines, rep = parsed or parse_bank(filename, data, mapping)
    if not lines:
        raise ValueError("Aucune opération reconnue dans le relevé")
    sha, path = store_raw(data, filename, con)
    if con.execute("SELECT 1 FROM imports WHERE entity_id=? AND sha256=? AND actif=1", (entity_id, sha)).fetchone():
        return {"doublon": True, "message": "Relevé identique déjà importé"}
    if _same_statement(con, entity_id, bank_account, lines):
        return {"doublon": True, "message": "Même relevé déjà importé (autre format)"}
    cur = con.execute("INSERT INTO imports(entity_id,kind,filename,sha256,size,stored_path,imported_at,user_id,report_json,bank_account) "
                      "VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (entity_id, "bank", filename, sha, len(data), path, now(), user and user["id"],
                       json.dumps(rep.__dict__, default=str, ensure_ascii=False), bank_account))
    iid = cur.lastrowid
    con.executemany("INSERT INTO bank_lines VALUES(?,?,?,?,?,?,?,?,?)",
                    [(iid, b.line_no, b.date_operation.isoformat(), b.date_valeur and b.date_valeur.isoformat(), b.libelle,
                      str(b.debit), str(b.credit), None if b.solde is None else str(b.solde), b.reference) for b in lines])
    audit(con, user, "IMPORT_RELEVE", "import", iid, entity_id, after={"fichier": filename, "sha256": sha, "operations": len(lines),
                                                                     "compte": bank_account, "qualite": len(rep.quality)})
    return {"import_id": iid, "operations": len(lines), "rapport": rep.__dict__}


def create_dossier(con, entity_id, label, start, end, user) -> int:
    cur = con.execute("INSERT INTO dossiers(entity_id,label,start,end,created) VALUES(?,?,?,?,?)", (entity_id, label, start, end, now()))
    did = cur.lastrowid
    for i, lab in enumerate(load_rules()["checklist"], 1):
        con.execute("INSERT INTO checklist(dossier_id,step,label) VALUES(?,?,?)", (did, i, lab))
    audit(con, user, "CREATION_DOSSIER", "dossier", did, entity_id, after={"label": label, "debut": start, "fin": end})
    return did


def set_step(con, did, step, statut, commentaire, user):
    before = row(con.execute("SELECT * FROM checklist WHERE dossier_id=? AND step=?", (did, step)).fetchone())
    con.execute("UPDATE checklist SET statut=?, commentaire=?, updated_by=?, updated_at=? WHERE dossier_id=? AND step=?",
                (statut, commentaire, user and user["username"] or "système", now(), did, step))
    eid = con.execute("SELECT entity_id FROM dossiers WHERE id=?", (did,)).fetchone()["entity_id"]
    audit(con, user, "CHECKLIST", "checklist", f"{did}:{step}", eid, before=before, after={"statut": statut, "commentaire": commentaire})


def load_entries(con, entity_id) -> tuple[list[Entry], dict | None]:
    imp = con.execute("SELECT * FROM imports WHERE entity_id=? AND kind='gl' AND actif=1 ORDER BY id DESC LIMIT 1", (entity_id,)).fetchone()
    if not imp:
        return [], None
    es = [Entry(r["line_no"], r["account"], _d(r["date"]), r["journal"], r["piece"], r["libelle"], r["lettrage"],
                Decimal(r["debit"]), Decimal(r["credit"]), _d(r["date_piece"]), _d(r["date_echeance"]), r["account_label"] or "")
          for r in con.execute("SELECT * FROM entries WHERE import_id=? ORDER BY line_no", (imp["id"],))]
    return es, dict(imp)


def load_bank(con, entity_id) -> tuple[list[BankLine], str | None, dict | None]:
    imps = con.execute("SELECT * FROM imports WHERE entity_id=? AND kind='bank' AND actif=1 ORDER BY id", (entity_id,)).fetchall()
    if not imps:
        return [], None, None
    last = imps[-1]
    acc = last["bank_account"]
    lines = []
    for imp in [i for i in imps if i["bank_account"] == acc]:
        for r in con.execute("SELECT * FROM bank_lines WHERE import_id=? ORDER BY line_no", (imp["id"],)):
            lines.append(BankLine(r["line_no"] + imp["id"] * 1_000_000, _d(r["date_operation"]), _d(r["date_valeur"]), r["libelle"],
                                  Decimal(r["debit"]), Decimal(r["credit"]), None if r["solde"] is None else Decimal(r["solde"]), r["reference"] or ""))
    lines.sort(key=lambda b: (b.date_operation, b.line_no))
    return lines, acc, dict(last)


def load_bank_all(con, entity_id) -> tuple[dict, list[dict]]:
    """Toutes les lignes de relevé par compte de banque + les rapports de qualité des imports."""
    by_acc, quality = {}, []
    for imp in con.execute("SELECT * FROM imports WHERE entity_id=? AND kind='bank' AND actif=1 ORDER BY id", (entity_id,)):
        acc = imp["bank_account"] or "?"
        for r in con.execute("SELECT * FROM bank_lines WHERE import_id=? ORDER BY line_no", (imp["id"],)):
            by_acc.setdefault(acc, []).append(BankLine(r["line_no"] + imp["id"] * 1_000_000, _d(r["date_operation"]), _d(r["date_valeur"]), r["libelle"],
                                                       Decimal(r["debit"]), Decimal(r["credit"]), None if r["solde"] is None else Decimal(r["solde"]), r["reference"] or ""))
        quality += json.loads(imp["report_json"] or "{}").get("quality", [])
    for v in by_acc.values():
        v.sort(key=lambda b: (b.date_operation, b.line_no))
    return by_acc, quality


def declared_vat(con, entity_id) -> dict:
    return {r["mois"]: {"tva_due": r["tva_due"], "credit": r["credit"]}
            for r in con.execute("SELECT * FROM tva_declarations WHERE entity_id=?", (entity_id,))}


# ---------------------------------------------------------------- TVA : vérifications de l'équipe et déclarations EDI
def import_tva(con, entity_id: int, source: str, filename: str, periode: str, resume: dict, lignes: list[dict], data: bytes,
               user, complement: bool = False) -> dict:
    """Enregistre une source de TVA pour une période. Une seule version active par société / source / période :
    la plus aboutie (VF > V3 > V2 > V1), et à rang égal la dernière déposée."""
    from app.ingestion.tva_equipe import version_rank
    sha, path = store_raw(data, filename, con)
    if con.execute("SELECT 1 FROM tva_sources WHERE entity_id=? AND sha256=? AND periode=? AND actif=1",
                   (entity_id, sha, periode)).fetchone():
        return {"doublon": True}
    from app.ingestion.tva_equipe import pdf_part
    rang = version_rank(filename)
    part = pdf_part(filename)
    cur = con.execute("SELECT id, rang, filename FROM tva_sources WHERE entity_id=? AND source=? AND periode=? AND complement=? AND actif=1",
                      (entity_id, source, periode, int(complement))).fetchall()
    # un relevé PDF ne couvre qu'un côté (déductions ou encaissements) : il ne remplace que le même côté ou un classeur complet
    cur = [c for c in cur if not part or pdf_part(c["filename"]) in ("", part)]
    actif = all(rang >= (c["rang"] or 0) for c in cur)
    if actif:
        for c in cur:
            con.execute("UPDATE tva_sources SET actif=0 WHERE id=?", (c["id"],))
    con.execute("INSERT INTO tva_sources(entity_id, source, periode, complement, filename, sha256, stored_path, rang, imported_at,"
                " user_id, resume_json, lignes_json, actif) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (entity_id, source, periode, int(complement), filename, sha, path, rang, now(), user and user["id"],
                 json.dumps(resume, ensure_ascii=False, default=str), json.dumps(lignes, ensure_ascii=False, default=str), int(actif)))
    audit(con, user, "IMPORT_TVA_" + source, "tva_sources", None, entity_id,
          after={"fichier": filename, "periode": periode, "lignes": len(lignes), "actif": actif})
    return {"periode": periode, "lignes": len(lignes), "actif": actif,
            "ignore": None if actif else f"version antérieure : {cur[0]['filename']} reste la référence"}


def load_tva_sources(con, entity_id: int) -> dict:
    out: dict = {}
    for r in con.execute("SELECT * FROM tva_sources WHERE entity_id=? AND actif=1 ORDER BY complement, id", (entity_id,)):
        key = "equipe" if r["source"] == "EQUIPE" else "edi"
        slot = out.setdefault(r["periode"], {}).setdefault(key, {"lignes": [], "fichiers": [], "resume": {}})
        lignes = [{**l, "fichier": r["filename"]} for l in json.loads(r["lignes_json"] or "[]")]
        slot["lignes"] += lignes
        slot["fichiers"].append(r["filename"] + (" (complément groupe)" if r["complement"] else ""))
        res = json.loads(r["resume_json"] or "{}")
        if not r["complement"] and slot["resume"] and key == "equipe":  # relevés PDF déductions + encaissements
            m = dict(slot["resume"])
            for k in ("tva_deductible", "tva_exigible"):
                m[k] = str(Decimal(str(m.get(k) or 0)) + Decimal(str(res.get(k) or 0)))
            for k in ("nb_deductions", "nb_encaissements"):
                m[k] = int(m.get(k) or 0) + int(res.get(k) or 0)
            for k in ("total_ded_imprime", "total_enc_imprime", "credit_imprime"):
                m[k] = m.get(k) if m.get(k) not in (None, "") else res.get(k)
            m["onglets"] = list(m.get("onglets") or []) + list(res.get("onglets") or [])
            slot["resume"] = m
        elif not r["complement"]:
            slot["resume"] = res
            if key == "edi":
                slot.update({k: res.get(k) for k in ("tva_exigible", "tva_deductible", "credit_anterieur", "tva_due", "credit")})
        elif not slot["resume"]:
            slot["complement_only"] = True
    return out


def _entity_by_name(con, name: str):
    ents = [(e["code"], e["id"]) for e in con.execute("SELECT id, code FROM entities")]
    code = match_entity(name, [c for c, _ in ents])
    if code is None:
        return None, None
    if code.upper() in excluded_codes():
        raise ValueError(f"{code} est exclue du reporting")
    return code, next(i for c, i in ents if c == code)


def import_tva_file(kind: str, name: str, data: bytes, user=None) -> dict:
    """Fichier de vérification TVA de l'équipe (kind « tva_equipe ») ou déclaration EDI (« tva_edi »)."""
    from app.ingestion import tva_edi, tva_equipe
    from app.storage.db import tx
    with tx() as con:
        out = []
        if kind == "tva_equipe":
            code, eid = _entity_by_name(con, name)
            if eid is None:  # fichier « groupe » : un onglet par société, lignes à ajouter aux déclarations
                groups = []
                for title, rows in tva_equipe._sheets(name, data):
                    try:
                        c2, e2 = _entity_by_name(con, title)
                    except ValueError:
                        continue
                    if e2 is None:
                        continue
                    pers = tva_equipe.parse_workbook(f"TVA {title} {name}", _single_sheet(name, data, title))
                    groups += [(c2, e2, p, True) for p in pers]
                if not groups:
                    raise ValueError("Société non reconnue dans le nom du fichier TVA")
            elif name.lower().endswith(".pdf"):
                groups = [(code, eid, p, False) for p in tva_equipe.parse_pdf(name, data)]
                if not groups:
                    raise ValueError("Relevé PDF non reconnu (ni déductions ni encaissements)")
            else:
                groups = [(code, eid, p, False) for p in tva_equipe.parse_workbook(name, data)]
                if not groups:
                    raise ValueError("Aucun relevé des déductions ni des encaissements reconnu dans le fichier")
            touched = set()
            for c2, e2, per, comp in groups:
                r = import_tva(con, e2, "EQUIPE", name, per.periode, tva_equipe.summary(per),
                               [l.to_dict() for l in per.deductions + per.encaissements], data, user, comp)
                touched.add(e2)
                out.append({"entite": c2, **r})
        else:
            code, eid = _entity_by_name(con, name)
            if eid is None:
                raise ValueError("Société non reconnue dans le nom de la déclaration EDI")
            touched = {eid}
            for d in tva_edi.parse(name, data):
                lignes = d.pop("lignes", [])
                r = import_tva(con, eid, "EDI", name, d["periode"], d, lignes, data, user)
                out.append({"entite": code, **r})
                if d.get("tva_due") is not None or d.get("credit") is not None:
                    if "-T" not in d["periode"]:  # alimente aussi la saisie « déclaration déposée » du mois
                        con.execute("DELETE FROM tva_declarations WHERE entity_id=? AND mois=?", (eid, d["periode"]))
                        con.execute("INSERT INTO tva_declarations(entity_id, mois, tva_due, credit, saisi_par, saisi_le) VALUES(?,?,?,?,?,?)",
                                    (eid, d["periode"], d.get("tva_due"), d.get("credit"), "EDI", now()))
        for e2 in touched:
            d = con.execute("SELECT id FROM dossiers WHERE entity_id=? ORDER BY end DESC LIMIT 1", (e2,)).fetchone()
            if d:
                analyse_dossier(con, d["id"], user)
        if all(o.get("doublon") for o in out):
            return {"doublon": True, "fichier": name}
        return {"fichier": name, "type": "Vérification TVA équipe" if kind == "tva_equipe" else "Déclaration EDI",
                "entite": ", ".join(sorted({o["entite"] for o in out})),
                "lignes": sum(o.get("lignes", 0) for o in out), "periodes": [o.get("periode") for o in out],
                "ignores": [o["ignore"] for o in out if o.get("ignore")]}


def _single_sheet(name: str, data: bytes, title: str) -> bytes:
    """Classeur réduit à un onglet (fichier groupe : chaque onglet est traité comme le fichier d'une société)."""
    import io
    import openpyxl
    from app.ingestion import tva_equipe
    wb = openpyxl.Workbook()
    ws = wb.active
    for t, rows in tva_equipe._sheets(name, data):
        if t == title:
            ws.title = "DEC"
            for r in rows:
                ws.append(list(r))
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def analyse_dossier(con, did: int, user) -> dict:
    d = con.execute("SELECT * FROM dossiers WHERE id=?", (did,)).fetchone()
    rules = load_rules()
    entries, imp = load_entries(con, d["entity_id"])
    if not entries:
        raise ValueError("Aucun Grand Livre importé pour cette entité")
    bank, acc, bimp = load_bank(con, d["entity_id"])
    ests = [dict(r) for r in con.execute("SELECT * FROM estimations WHERE entity_id=?", (d["entity_id"],))]
    rules_db = [dict(r) for r in con.execute("SELECT * FROM rules WHERE actif=1 AND (entity_id IS NULL OR entity_id=?)", (d["entity_id"],))]
    rep = json.loads(imp["report_json"])
    days = (datetime.now().astimezone() - datetime.fromisoformat(imp["imported_at"])).days
    bank_all, bank_q = load_bank_all(con, d["entity_id"])
    res = run_analysis(entries, rules, _d(d["start"]), _d(d["end"]), bank, acc, ests, rules_db, days,
                       (rep.get("quality") or []) + bank_q, bank_all, declared_vat(con, d["entity_id"]),
                       load_tva_sources(con, d["entity_id"]))
    res["imports"] = {"gl": {k: imp[k] for k in ("filename", "sha256", "imported_at")},
                      "banque": bimp and {k: bimp[k] for k in ("filename", "sha256", "imported_at", "bank_account")}}
    ts = now()
    con.execute("UPDATE anomalies SET present=0 WHERE dossier_id=?", (did,))
    for a in res["anomalies"]:
        ex = con.execute("SELECT id, statut FROM anomalies WHERE dossier_id=? AND fingerprint=?", (did, a["fingerprint"])).fetchone()
        det = json.dumps(a.get("details", {}), default=str, ensure_ascii=False)
        if ex:
            con.execute("UPDATE anomalies SET message=?, details_json=?, criticite=?, last_seen=?, present=1 WHERE id=?",
                        (a["message"], det, a["criticite"], ts, ex["id"]))
            if a.get("auto_justification") and ex["statut"] == "Ouvert":
                con.execute("UPDATE anomalies SET statut='Justifié par comptable', justification=?, auto=1 WHERE id=?",
                            (a["auto_justification"], ex["id"]))
        else:
            st, just, auto = ("Justifié par comptable", a["auto_justification"], 1) if a.get("auto_justification") else ("Ouvert", None, 0)
            con.execute("INSERT INTO anomalies(dossier_id,fingerprint,code,categorie,criticite,message,details_json,statut,justification,auto,first_seen,last_seen) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                        (did, a["fingerprint"], a["code"], a["categorie"], a["criticite"], a["message"], det, st, just, auto, ts, ts))
    con.execute("UPDATE drafts SET present=0 WHERE dossier_id=?", (did,))
    for dr in res["brouillard"]:
        ex = con.execute("SELECT id FROM drafts WHERE dossier_id=? AND fingerprint=?", (did, dr["fingerprint"])).fetchone()
        if ex:
            con.execute("UPDATE drafts SET payload_json=?, present=1 WHERE id=?", (json.dumps(dr, ensure_ascii=False), ex["id"]))
        else:
            con.execute("INSERT INTO drafts(dossier_id,fingerprint,payload_json) VALUES(?,?,?)", (did, dr["fingerprint"], json.dumps(dr, ensure_ascii=False)))
    slim = {k: v for k, v in res.items() if k not in ("anomalies", "brouillard")}
    con.execute("UPDATE dossiers SET last_run=?, result_json=?, rules_version=? WHERE id=?",
                (ts, json.dumps(slim, default=str, ensure_ascii=False), rules.get("version", "") + "/" + rules_hash(rules), did))
    audit(con, user, "ANALYSE", "dossier", did, d["entity_id"], after={"kpis": res["kpis"], "regles": rules.get("version")})
    return slim


def dossier_view(con, did: int) -> dict:
    d = row(con.execute("SELECT * FROM dossiers WHERE id=?", (did,)).fetchone())
    if not d:
        return None
    res = json.loads(d.pop("result_json") or "{}")
    ent = row(con.execute("SELECT * FROM entities WHERE id=?", (d["entity_id"],)).fetchone())
    anomalies = [{**dict(r), "details": json.loads(r["details_json"] or "{}")} for r in
                 con.execute("SELECT * FROM anomalies WHERE dossier_id=? AND present=1 ORDER BY CASE criticite WHEN 'Élevée' THEN 0 WHEN 'Moyenne' THEN 1 ELSE 2 END, id", (did,))]
    from app.engines.catalogue import enrich
    for a in anomalies:
        a.pop("details_json", None)
        enrich(a)
    drafts = [{**json.loads(r["payload_json"]), "id": r["id"], "statut": r["statut"], "commentaire": r["commentaire"]}
              for r in con.execute("SELECT * FROM drafts WHERE dossier_id=? AND present=1 ORDER BY id", (did,))]
    checklist = [dict(r) for r in con.execute("SELECT * FROM checklist WHERE dossier_id=? ORDER BY step", (did,))]
    ests = [dict(r) for r in con.execute("SELECT * FROM estimations WHERE entity_id=? ORDER BY date", (d["entity_id"],))]
    return {"dossier": d, "entite": ent, "resultat": res, "anomalies": anomalies, "brouillard": drafts,
            "checklist": checklist, "estimations": ests}


ANOMALY_TRANSITIONS = {
    "COMPTABLE": {"Ouvert", "Justifié par comptable"},
    "VERIFICATEUR": {"Validé", "Rejeté", "Complément demandé", "Ouvert"},
    "ADMIN": set(),  # séparation des tâches : l'administrateur gère les comptes, il ne valide pas
}
DRAFT_TRANSITIONS = {"COMPTABLE": {"Proposé", "Prêt pour revue"}, "VERIFICATEUR": {"Validé", "Rejeté", "Complément demandé"}, "ADMIN": set()}


# --------------------------------------------------------------------------- import automatique
def classify_file(path: Path, rules: dict) -> str | None:
    """'gl', 'bank' ou None (fichier non exploitable)."""
    name = path.name.lower()
    if name.startswith("~$"):
        return None
    parts = [x.lower() for x in path.parts[:-1]]
    # Dossiers de dépôt « AL KALIM / Migration … » : le dossier fixe le type, quel que soit le nom du fichier
    mig = next((_alnum(x) for x in reversed(parts) if _alnum(x).startswith("MIGRATION")), "")
    if mig:
        suf = path.suffix.lower()
        if "CNSS" in mig:
            return None  # déclarations CNSS : conservées, contrôle des paiements fait à partir du Grand Livre
        if mig.startswith("MIGRATIONGL") or "GRANDLIVRE" in mig:
            return "gl" if suf in GL_EXT else None
        if "RELEV" in mig or "BANQUE" in mig:
            return "bank" if suf in GL_EXT | {".pdf"} else None
        if "TVA" in mig:
            from app.ingestion.tva_equipe import pdf_part
            if suf == ".xml" or "EDI" in _alnum(path.stem).split() or re.search(r"\bedi\b", name):
                return "tva_edi" if suf in GL_EXT | {".pdf", ".xml"} else None
            if suf in (".xlsx", ".xls", ".xlsm") or (suf == ".pdf" and pdf_part(path.name)):
                return "tva_equipe"
            return None
    if path.suffix.lower() == ".xml" or "edi" in parts or re.search(r"\bedi\b", name):
        return "tva_edi" if path.suffix.lower() in GL_EXT | {".pdf", ".xml"} else None
    in_tva = any(x == "tva" or x.startswith("tva ") for x in parts)
    if path.suffix.lower() in (".xlsx", ".xls", ".xlsm") and (name.startswith(("tva ", "tva_", "tva-", "tav ")) or in_tva):
        return "tva_equipe"
    from app.ingestion.tva_equipe import pdf_part
    if path.suffix.lower() == ".pdf" and in_tva and pdf_part(path.name):  # relevés « _T-DED_ » / « _T-ENC_ » à déclarer
        return "tva_equipe"
    if in_tva:  # relevés, factures et archives rangés avec les dossiers TVA : déjà traités ailleurs
        return None
    if path.suffix.lower() not in GL_EXT | {".pdf"}:
        return None
    motifs = rules.get("import_auto", {}).get("motifs_releve", [])
    if any(m in name for m in motifs):
        return "bank"
    if name.startswith(("gl ", "gl_", "gl-")) or re.search(r"[ _-]gl[ _-]", name) or "grand livre" in name or "grand-livre" in name or "grandlivre" in name:
        return "gl"
    if path.suffix.lower() == ".pdf":
        return None
    try:  # détection par le contenu
        from app.ingestion.readers import read_rows
        from app.ingestion.sage_gl import detect_header, looks_like_raw_sage
        rows, _, _ = read_rows(path)
        if looks_like_raw_sage(rows) or detect_header(rows)[0] is not None:
            return "gl"
    except Exception:
        return None
    return None


def scan_candidates(rules: dict) -> list[tuple[str, Path]]:
    from app.core.config import ROOT
    cfg = rules.get("import_auto", {})
    excl = {e.lower() for e in cfg.get("exclure", [])}
    out = []
    import os
    dirs = [os.environ["AKALIM_IMPORT_DIR"]] if os.environ.get("AKALIM_IMPORT_DIR") else cfg.get("dossiers", [".."])
    for d in dirs:
        base = (ROOT / d).resolve()
        if not base.is_dir():
            continue
        for f in sorted(base.rglob("*")):
            if not f.is_file():
                continue
            try:
                rel = f.relative_to(base)
            except ValueError:
                continue
            parts = {p.lower() for p in rel.parts[:-1]}
            if parts & excl or ROOT.resolve() in f.resolve().parents:
                continue
            kind = classify_file(f, rules)
            if kind:
                out.append((kind, f))
    return out


def select_files(rules: dict) -> list[tuple[str, str | None, Path]]:
    """Fichiers à importer, dans l'ordre : un Grand Livre par société (.xlsx préféré, puis le plus récent), puis les relevés."""
    from app.ingestion.sage_gl import entity_from_filename
    cands = scan_candidates(rules)
    gl_by_ent: dict[str, Path] = {}
    excl = excluded_codes(rules)
    for kind, f in cands:
        if kind == "gl":
            code = entity_from_filename(f.name)
            if code.upper() in excl or _alnum(code) in {_alnum(c) for c in excl}:
                continue
            key = next((k for k in gl_by_ent if _alnum(k) == _alnum(code) or (len(_alnum(k)) >= 6 and match_entity(f.name, [k]))), code)
            cur = gl_by_ent.get(key)
            if cur is None:
                gl_by_ent[key] = f
                continue
            dt = f.stat().st_mtime - cur.stat().st_mtime
            # un Grand Livre plus récent d'au moins un jour remplace l'ancien ; sinon, à date égale, le .xlsx est préféré
            if dt > 86400 or (abs(dt) <= 86400 and ((f.suffix.lower() == ".xlsx" and cur.suffix.lower() != ".xlsx") or
                                                   (f.suffix.lower() == cur.suffix.lower() and dt > 0))):
                gl_by_ent[key] = f
    out = [("gl", code, f) for code, f in sorted(gl_by_ent.items())]
    banks = [f for kind, f in cands if kind == "bank" and not any(_alnum(c) in _alnum(f.name) for c in excl)]
    converted = {f.stem.upper() for f in banks if f.suffix.lower() != ".pdf"}
    # un relevé PDF déjà converti en Excel (même nom) n'est importé qu'une fois, sous sa version Excel
    out += [("bank", None, f) for f in banks if not (f.suffix.lower() == ".pdf" and f.stem.upper() in converted)]
    # TVA : du plus ancien au plus récent (à version égale, le dernier déposé fait foi), sociétés exclues écartées
    tvas = [(k, f) for k, f in cands if k in ("tva_equipe", "tva_edi") and not any(c in _alnum(f.name) for c in map(_alnum, excl))]
    out += [(k, None, f) for k, f in sorted(tvas, key=lambda t: t[1].stat().st_mtime)]
    return out


def _alnum(s: str) -> str:
    import re
    import unicodedata
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().upper()
    return re.sub(r"[^A-Z0-9]", "", s)


def _lev1(a: str, b: str) -> bool:
    """Distance d'édition ≤ 1 (faute de frappe dans un nom de fichier : WORKNSHAE, ARTIRENIUM…)."""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) <= 1
    lo, hi = sorted((a, b), key=len)
    return any(hi[:k] + hi[k + 1:] == lo for k in range(len(hi)))


def match_entity(filename: str, codes: list[str]) -> str | None:
    """Société désignée par un nom de fichier, tolérante à la ponctuation (CHEFCH-CO = CHEFCH&CO, ALKALIM = AL KALIM)
    et, pour les noms longs, à une faute de frappe."""
    n = _alnum(Path(filename).stem)
    exact = [c for c in codes if _alnum(c) and _alnum(c) in n]
    if exact:
        return max(exact, key=lambda c: len(_alnum(c)))
    fuzzy = []
    for c in codes:
        k = _alnum(c)
        if len(k) < 6:
            continue
        for L in (len(k) - 1, len(k), len(k) + 1):
            if any(_lev1(n[i:i + L], k) for i in range(0, max(0, len(n) - L) + 1)):
                fuzzy.append(c)
                break
    return fuzzy[0] if len(fuzzy) == 1 else None


def import_one(kind: str, name: str, data: bytes, user=None, code: str | None = None) -> dict:
    """Importe un fichier (Grand Livre, relevé, vérification TVA de l'équipe ou déclaration EDI) et relance l'analyse."""
    from app.storage.db import tx
    if kind in ("tva_equipe", "tva_edi"):
        return import_tva_file(kind, name, data, user)
    with tx() as con:
        if kind == "gl":
            r = import_gl(con, name, data, user, code)
            if r.get("doublon"):
                return {"doublon": True, "fichier": name}
            ent = con.execute("SELECT entity_id FROM dossiers WHERE id=?", (r["dossier_id"],)).fetchone()
            if ent:
                reassign_bank_accounts(con, ent["entity_id"])
            analyse_dossier(con, r["dossier_id"], user)
            return {"fichier": name, "entite": (code or "").upper() or r.get("entity_id"), "type": "Grand Livre", "lignes": r["lignes"]}
        ents = [(e["code"], e["id"]) for e in con.execute("SELECT id, code FROM entities")]
        code_hit = match_entity(name, [c for c, _ in ents])
        if code_hit is None:
            raise ValueError("Société non reconnue dans le nom du relevé")
        if code_hit.upper() in excluded_codes():
            raise ValueError(f"{code_hit} est exclue du reporting")
        hit = next(eid for c, eid in ents if c == code_hit)
        d = con.execute("SELECT id, result_json FROM dossiers WHERE entity_id=? ORDER BY end DESC LIMIT 1", (hit,)).fetchone()
        acc = json.loads(d["result_json"] or "{}").get("compte_banque_rapproche") if d else None
        parsed = parse_bank(name, data)
        acc = guess_bank_account(con, hit, parsed[0], acc, parsed[1].mapping.get("rib"))
        r = import_bank(con, hit, name, data, user, acc, parsed=parsed)
        if r.get("doublon"):
            return {"doublon": True, "fichier": name}
        dedupe_bank_imports(con, hit)
        reassign_bank_accounts(con, hit)
        if d:
            analyse_dossier(con, d["id"], user)
        return {"fichier": name, "entite": next(c for c, e in ents if e == hit), "type": "Relevé bancaire", "lignes": r.get("operations")}


def record_import_run(res: dict, user=None, origine: str = "dossier_local") -> None:
    from app.storage.db import tx
    with tx() as con:
        con.execute("INSERT OR REPLACE INTO settings VALUES('import_auto', ?)", (json.dumps(res, ensure_ascii=False, default=str),))
        if res["importes"]:
            audit(con, user, "IMPORT_AUTOMATIQUE", origine, "", None, after={"importes": len(res["importes"]), "erreurs": len(res["erreurs"])})


def auto_import(rules: dict, user=None) -> dict:
    """Importe les GL puis les relevés nouveaux (empreinte SHA-256 inconnue). Préfère .xlsx à .txt pour une même société."""
    import hashlib
    from app.storage.db import tx
    files = select_files(rules)
    with tx() as con:
        known = {r["sha256"] for r in con.execute("SELECT sha256 FROM imports")}
    res = {"date": now(), "fichiers_vus": len(scan_candidates(rules)), "importes": [], "ignores": 0, "erreurs": []}
    for kind, code, f in files:
        data = f.read_bytes()
        if hashlib.sha256(data).hexdigest() in known:
            res["ignores"] += 1
            continue
        try:
            r = import_one(kind, f.name, data, user, code)
            if not r.get("doublon"):
                r["fichier"] = str(f)
                res["importes"].append(r)
        except Exception as e:  # noqa
            res["erreurs"].append({"fichier": str(f), "erreur": str(e)})
    record_import_run(res, user)
    return res


def echeancier_for(con, did: int, side: str, ref: date | None = None) -> dict:
    from app.engines import echeancier as ech
    rules = load_rules()
    d = con.execute("SELECT * FROM dossiers WHERE id=?", (did,)).fetchone()
    res = json.loads(d["result_json"] or "{}")
    rows = res.get("loi6921", {}).get(side, {}).get("rows", [])
    if ref is None:
        ref = date.today() if rules.get("echeancier", {}).get("date_reference", "aujourdhui") == "aujourdhui" else _d(d["end"])
    rel = [dict(r) for r in con.execute("SELECT * FROM relances WHERE entity_id=? AND side=?", (d["entity_id"], side))]
    out = ech.build(rows, ref, rules, side, rel)
    out["historique_relances"] = sorted(rel, key=lambda r: r["created"], reverse=True)[:200]
    return out


def refresh_stale(rules: dict) -> int:
    """Ré-analyse les dossiers calculés avec une autre version des règles ou du moteur."""
    from app.core.config import rules_hash
    from app.storage.db import tx
    cur = rules.get("version", "") + "/" + rules_hash(rules)
    n = 0
    with tx() as con:
        ids = [r["id"] for r in con.execute("SELECT id FROM dossiers WHERE rules_version IS NULL OR rules_version<>? OR result_json NOT LIKE '%tva_verifiee%'", (cur,))]
        for e in con.execute("SELECT id FROM entities").fetchall():  # relevés reçus en double (avant la règle d'unicité)
            if dedupe_bank_imports(con, e["id"]):
                reassign_bank_accounts(con, e["id"])
                ids += [r["id"] for r in con.execute("SELECT id FROM dossiers WHERE entity_id=?", (e["id"],))]
        ids = sorted(set(ids))
    for did in ids:
        try:
            with tx() as con:
                analyse_dossier(con, did, None)
                n += 1
        except Exception as e:  # noqa
            print("[ré-analyse]", did, e)
    return n
