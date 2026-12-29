"""API FastAPI + service des pages web."""
from __future__ import annotations

import hashlib
import json
import secrets
from pathlib import Path

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import exports, services
from app.core.config import ROOT, load_rules, rules_hash, save_rules
from app.security import (IP_MAX_ATTEMPTS, IP_WINDOW_MIN, LOCK_MIN, MAX_FAILED, SESSION_IDLE_MIN, SESSION_MAX_H, generate_password,
                          hash_password, needs_rehash, new_token, policy_errors, token_hash, verify_password)
from app.storage.db import audit, init_db, now, row, tx, verify_audit_chain

WEB = ROOT / "app" / "web"
from contextlib import asynccontextmanager


import os
import threading
import time
from datetime import date


def _auto_loop(stop: threading.Event):
    try:
        services.refresh_stale(load_rules())
    except Exception as e:  # noqa
        print("[ré-analyse]", e)
    while not stop.is_set():
        try:
            rules = load_rules()
            cfg = rules.get("import_auto", {})
            if cfg.get("actif") and os.environ.get("AKALIM_MODE") != "cloud":
                services.auto_import(rules)
            wait = max(30, int(cfg.get("intervalle_secondes", 120)))
        except Exception as e:  # noqa
            print("[import auto]", e)
            wait = 120
        stop.wait(wait)


@asynccontextmanager
async def lifespan(_app):
    from app.storage.db import IS_PG
    print(f"[AkalimAudit] base de données : {'PostgreSQL' if IS_PG else 'SQLite locale'}"
          f"{' — ATTENTION : DATABASE_URL présente mais illisible' if os.environ.get('DATABASE_URL') and not IS_PG else ''}", flush=True)
    init_db()
    stop = threading.Event()
    if os.environ.get("AKALIM_NO_AUTOIMPORT") != "1":
        threading.Thread(target=_auto_loop, args=(stop,), daemon=True).start()
    yield
    stop.set()


app = FastAPI(title="AkalimAudit", version="3.0", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

MAX_BODY = 60 * 1024 * 1024
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    cl = request.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > MAX_BODY:
        return JSONResponse({"detail": "Fichier trop volumineux (60 Mo maximum)"}, status_code=413)
    resp = await call_next(request)
    h = resp.headers
    h["Content-Security-Policy"] = CSP
    h["X-Content-Type-Options"] = "nosniff"
    h["X-Frame-Options"] = "DENY"
    h["Referrer-Policy"] = "no-referrer"
    h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
    h["Cross-Origin-Opener-Policy"] = "same-origin"
    h["Cross-Origin-Resource-Policy"] = "same-origin"
    if request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-proto") == "https" or request.url.scheme == "https":
        h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if request.url.path.startswith("/api/"):
        h["Cache-Control"] = "no-store"
    return resp


def client_ip(request: Request) -> str:
    xff = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
    return request.headers.get("cf-connecting-ip") or xff or (request.client.host if request.client else "?")


def is_local(request: Request) -> bool:
    """Requête émise depuis le poste lui-même (et non relayée par un tunnel Cloudflare ou ngrok)."""
    host = (request.headers.get("host") or "").split(":")[0].strip("[]").lower()
    return not request.headers.get("cf-connecting-ip") and not request.headers.get("x-forwarded-for") and \
        host in ("127.0.0.1", "localhost", "::1", "testserver") and \
        (request.client and request.client.host in ("127.0.0.1", "::1", "localhost", "testclient"))


# ---------- Auth / RBAC ----------
PASSWORD_FREE = {"/api/me", "/api/password", "/api/logout"}


def _session_user(con, token: str):
    from datetime import datetime, timedelta
    th = token_hash(token)
    r = con.execute("SELECT s.created AS s_created, s.last_seen, u.* FROM sessions s JOIN users u ON u.id=s.user_id "
                    "WHERE s.token_hash=? AND u.actif=1", (th,)).fetchone()
    if not r:
        return None
    nowdt = datetime.fromisoformat(now())
    if nowdt - datetime.fromisoformat(r["s_created"]) > timedelta(hours=SESSION_MAX_H) or \
            nowdt - datetime.fromisoformat(r["last_seen"]) > timedelta(minutes=SESSION_IDLE_MIN):
        con.execute("DELETE FROM sessions WHERE token_hash=?", (th,))
        return None
    if nowdt - datetime.fromisoformat(r["last_seen"]) > timedelta(minutes=1):
        con.execute("UPDATE sessions SET last_seen=? WHERE token_hash=?", (now(), th))
    return r


def current_user(request: Request, authorization: str | None = Header(default=None)):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "Non authentifié")
    with tx() as con:
        r = _session_user(con, authorization[7:])
    if not r:
        raise HTTPException(401, "Session expirée")
    if r["must_change"] and request.url.path not in PASSWORD_FREE:
        raise HTTPException(403, "Changement de mot de passe requis")
    return {"id": r["id"], "username": r["username"], "nom": r["nom"], "role": r["role"], "must_change": bool(r["must_change"])}


def require(*roles):
    def dep(u=Depends(current_user)):
        if u["role"] not in roles:
            raise HTTPException(403, f"Action réservée au rôle {' / '.join(roles)}")
        return u
    return dep


class Login(BaseModel):
    username: str
    password: str


@app.post("/api/login")
def login(body: Login, request: Request):
    from datetime import datetime, timedelta
    ip = client_ip(request)
    uname = body.username.strip().lower()[:64]
    fail = None
    with tx() as con:
        since = (datetime.fromisoformat(now()) - timedelta(minutes=IP_WINDOW_MIN)).isoformat()
        con.execute("DELETE FROM login_attempts WHERE ts<?", (since,))
        if con.execute("SELECT COUNT(*) n FROM login_attempts WHERE ip=? AND ok=0", (ip,)).fetchone()["n"] >= IP_MAX_ATTEMPTS:
            fail = (429, f"Trop de tentatives depuis cette adresse. Réessayez dans {IP_WINDOW_MIN} minutes.")
    if fail:
        raise HTTPException(*fail)
    with tx() as con:
        u = con.execute("SELECT * FROM users WHERE username=?", (uname,)).fetchone()
        locked = u and u["locked_until"] and u["locked_until"] > now()
        ok = bool(u) and u["actif"] == 1 and not locked and verify_password(body.password[:256], u["salt"], u["pwd_hash"])
        if not u:
            verify_password(body.password[:256], "x" * 32, "pbkdf2_sha256$600000$00")  # temps constant
        con.execute("INSERT INTO login_attempts VALUES(?,?,?)", (ip, now(), int(ok)))
        if not ok:
            if u and not locked:
                failed = (u["failed"] or 0) + 1
                lock = (datetime.fromisoformat(now()) + timedelta(minutes=LOCK_MIN)).isoformat() if failed >= MAX_FAILED else None
                con.execute("UPDATE users SET failed=?, locked_until=? WHERE id=?", (0 if lock else failed, lock, u["id"]))
                if lock:
                    audit(con, None, "VERROUILLAGE_COMPTE", "user", u["id"], after={"username": uname, "ip": ip, "minutes": LOCK_MIN})
            audit(con, None, "ECHEC_CONNEXION", "user", uname, after={"ip": ip})
            fail = (423, f"Compte verrouillé temporairement après {MAX_FAILED} échecs. Réessayez dans {LOCK_MIN} minutes.") if locked \
                else (401, "Identifiant ou mot de passe incorrect")
    if fail:
        raise HTTPException(*fail)
    with tx() as con:
        tok, th = new_token()
        con.execute("INSERT INTO sessions(token_hash,user_id,created,last_seen,ip,ua) VALUES(?,?,?,?,?,?)",
                    (th, u["id"], now(), now(), ip, (request.headers.get("user-agent") or "")[:200]))
        con.execute("UPDATE users SET failed=0, locked_until=NULL, last_login=? WHERE id=?", (now(), u["id"]))
        if needs_rehash(u["pwd_hash"]):
            salt, h = hash_password(body.password)
            con.execute("UPDATE users SET salt=?, pwd_hash=? WHERE id=?", (salt, h, u["id"]))
        user = {"id": u["id"], "username": u["username"], "nom": u["nom"], "role": u["role"], "must_change": bool(u["must_change"])}
        audit(con, user, "CONNEXION", "user", u["id"], after={"ip": ip})
    return {"token": tok, "user": user}


@app.post("/api/logout")
def logout(authorization: str | None = Header(default=None), u=Depends(current_user)):
    with tx() as con:
        con.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash(authorization[7:]),))
        audit(con, u, "DECONNEXION", "user", u["id"])
    return {"ok": True}


class Pwd(BaseModel):
    ancien: str
    nouveau: str


@app.post("/api/password")
def change_pwd(body: Pwd, authorization: str | None = Header(default=None), u=Depends(current_user)):
    errs = policy_errors(body.nouveau, u["username"])
    if errs:
        raise HTTPException(400, "Mot de passe trop faible : " + ", ".join(errs))
    with tx() as con:
        r = con.execute("SELECT * FROM users WHERE id=?", (u["id"],)).fetchone()
        if not verify_password(body.ancien, r["salt"], r["pwd_hash"]):
            raise HTTPException(400, "Mot de passe actuel incorrect")
        if verify_password(body.nouveau, r["salt"], r["pwd_hash"]):
            raise HTTPException(400, "Le nouveau mot de passe doit être différent de l'actuel")
        salt, h = hash_password(body.nouveau)
        con.execute("UPDATE users SET salt=?, pwd_hash=?, must_change=0, pwd_changed=? WHERE id=?", (salt, h, now(), u["id"]))
        con.execute("DELETE FROM sessions WHERE user_id=? AND token_hash<>?", (u["id"], token_hash(authorization[7:])))
        audit(con, u, "CHANGEMENT_MOT_DE_PASSE", "user", u["id"])
    return {"ok": True}


@app.get("/api/me")
def me(u=Depends(current_user)):
    return u


@app.get("/api/health")
def health():
    return {"ok": True}


# ---------- Administration des comptes ----------
ROLES = ("ADMIN", "COMPTABLE", "VERIFICATEUR")


class UserIn(BaseModel):
    username: str
    nom: str
    role: str
    password: str | None = None


class UserPatch(BaseModel):
    nom: str | None = None
    role: str | None = None
    actif: bool | None = None


def _active_admins(con) -> int:
    return con.execute("SELECT COUNT(*) n FROM users WHERE role='ADMIN' AND actif=1").fetchone()["n"]


@app.get("/api/admin/users")
def admin_users(u=Depends(require("ADMIN"))):
    with tx() as con:
        rows = [dict(r) for r in con.execute(
            "SELECT id, username, nom, role, actif, must_change, locked_until, created, last_login, pwd_changed, "
            "(SELECT COUNT(*) FROM sessions s WHERE s.user_id=users.id) AS sessions FROM users ORDER BY role, username")]
    return rows


@app.get("/api/admin/password-suggestion")
def admin_pwd_suggestion(u=Depends(require("ADMIN"))):
    return {"password": generate_password()}


@app.post("/api/admin/users")
def admin_create(body: UserIn, u=Depends(require("ADMIN"))):
    import re as _re
    uname = body.username.strip().lower()
    if not _re.fullmatch(r"[a-z][a-z0-9._-]{2,31}", uname):
        raise HTTPException(400, "Identifiant : 3 à 32 caractères (lettres minuscules, chiffres, . _ -), commençant par une lettre")
    if body.role not in ROLES:
        raise HTTPException(400, "Rôle inconnu")
    pwd = body.password or generate_password()
    errs = policy_errors(pwd, uname)
    if errs:
        raise HTTPException(400, "Mot de passe trop faible : " + ", ".join(errs))
    salt, h = hash_password(pwd)
    with tx() as con:
        if con.execute("SELECT 1 FROM users WHERE username=?", (uname,)).fetchone():
            raise HTTPException(409, "Cet identifiant existe déjà")
        cur = con.execute("INSERT INTO users(username,nom,role,salt,pwd_hash,must_change,created,pwd_changed) VALUES(?,?,?,?,?,1,?,?)",
                          (uname, body.nom.strip()[:80], body.role, salt, h, now(), now()))
        audit(con, u, "CREATION_COMPTE", "user", cur.lastrowid, after={"username": uname, "role": body.role})
    return {"id": cur.lastrowid, "username": uname, "password": pwd, "must_change": True}


@app.patch("/api/admin/users/{uid}")
def admin_patch(uid: int, body: UserPatch, u=Depends(require("ADMIN"))):
    with tx() as con:
        t = con.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not t:
            raise HTTPException(404)
        if body.role and body.role not in ROLES:
            raise HTTPException(400, "Rôle inconnu")
        demote = (body.role and body.role != "ADMIN") or body.actif is False
        if t["role"] == "ADMIN" and t["actif"] and demote and _active_admins(con) <= 1:
            raise HTTPException(409, "Impossible : il doit rester au moins un administrateur actif")
        before = {"nom": t["nom"], "role": t["role"], "actif": t["actif"]}
        if body.nom is not None:
            con.execute("UPDATE users SET nom=? WHERE id=?", (body.nom.strip()[:80], uid))
        if body.role:
            con.execute("UPDATE users SET role=? WHERE id=?", (body.role, uid))
        if body.actif is not None:
            con.execute("UPDATE users SET actif=?, failed=0, locked_until=NULL WHERE id=?", (int(body.actif), uid))
            if not body.actif:
                con.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        if body.role and body.role != t["role"]:
            con.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        audit(con, u, "MODIF_COMPTE", "user", uid, before=before, after=body.model_dump(exclude_none=True))
    return {"ok": True}


@app.post("/api/admin/users/{uid}/reset")
def admin_reset(uid: int, u=Depends(require("ADMIN"))):
    pwd = generate_password()
    salt, h = hash_password(pwd)
    with tx() as con:
        t = con.execute("SELECT username FROM users WHERE id=?", (uid,)).fetchone()
        if not t:
            raise HTTPException(404)
        con.execute("UPDATE users SET salt=?, pwd_hash=?, must_change=1, failed=0, locked_until=NULL, pwd_changed=? WHERE id=?", (salt, h, now(), uid))
        con.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        audit(con, u, "REINIT_MOT_DE_PASSE", "user", uid, after={"username": t["username"]})
    return {"username": t["username"], "password": pwd, "must_change": True}


@app.delete("/api/admin/users/{uid}/sessions")
def admin_kill_sessions(uid: int, u=Depends(require("ADMIN"))):
    with tx() as con:
        n = con.execute("DELETE FROM sessions WHERE user_id=?", (uid,)).rowcount
        audit(con, u, "FERMETURE_SESSIONS", "user", uid, after={"sessions": n})
    return {"fermees": n}


@app.get("/api/admin/public-url")
def public_url(u=Depends(require("ADMIN"))):
    from app.storage.db import DATA_DIR
    p = DATA_DIR / "public_url.txt"
    return {"url": p.read_text(encoding="utf-8-sig").strip() if p.exists() else None}


# ---------- Entités / accueil ----------
@app.get("/api/entities")
def entities(u=Depends(current_user)):
    out = []
    excl = services.excluded_codes()
    with tx() as con:
        for e in con.execute("SELECT * FROM entities ORDER BY code"):
            if e["code"].upper() in excl:
                continue
            d = con.execute("SELECT * FROM dossiers WHERE entity_id=? ORDER BY end DESC, id DESC LIMIT 1", (e["id"],)).fetchone()
            card = dict(e)
            if d:
                res = json.loads(d["result_json"] or "{}")
                cl = con.execute("SELECT statut FROM checklist WHERE dossier_id=?", (d["id"],)).fetchall()
                stats = {r["statut"]: r["n"] for r in con.execute(
                    "SELECT statut, COUNT(*) n FROM anomalies WHERE dossier_id=? AND present=1 GROUP BY statut", (d["id"],))}
                crit_open = con.execute("SELECT COUNT(*) n FROM anomalies WHERE dossier_id=? AND present=1 AND criticite='Élevée' "
                                        "AND statut NOT IN ('Validé')", (d["id"],)).fetchone()["n"]
                card.update({"dossier_id": d["id"], "dossier_label": d["label"], "periode": [d["start"], d["end"]],
                             "last_run": d["last_run"], "kpis": res.get("kpis"),
                             "checklist_done": sum(1 for c in cl if c["statut"] in ("Terminé", "Visé")), "checklist_total": len(cl),
                             "anomalies_statuts": stats, "critiques_ouvertes": crit_open})
            imp = con.execute("SELECT imported_at, filename FROM imports WHERE entity_id=? AND kind='gl' AND actif=1 ORDER BY id DESC LIMIT 1", (e["id"],)).fetchone()
            bimp = con.execute("SELECT imported_at FROM imports WHERE entity_id=? AND kind='bank' AND actif=1 ORDER BY id DESC LIMIT 1", (e["id"],)).fetchone()
            card["dernier_import_gl"] = row(imp)
            if d:
                ec, ef = services.echeancier_for(con, d["id"], "clients"), services.echeancier_for(con, d["id"], "fournisseurs")
                card["echeancier"] = {"clients": ec["resume"], "fournisseurs": ef["resume"]}
                card["serie"] = [{"mois": m["mois"], "ca": m["ca"]} for m in res.get("serie_mensuelle", [])]
            card["releve_importe"] = bool(bimp)
            out.append(card)
    return out


class EntityPatch(BaseModel):
    nom: str | None = None
    ca_ht: str | None = None


@app.patch("/api/entities/{eid}")
def patch_entity(eid: int, body: EntityPatch, u=Depends(current_user)):
    with tx() as con:
        before = row(con.execute("SELECT * FROM entities WHERE id=?", (eid,)).fetchone())
        for k, v in body.model_dump(exclude_none=True).items():
            con.execute(f"UPDATE entities SET {k}=? WHERE id=?", (v, eid))
        audit(con, u, "MODIF_ENTITE", "entity", eid, eid, before, body.model_dump(exclude_none=True))
    return {"ok": True}


# ---------- Imports ----------
@app.post("/api/import/gl")
async def import_gl(file: UploadFile = File(...), entity_code: str | None = Form(None), mapping: str | None = Form(None),
                    u=Depends(require("COMPTABLE"))):
    data = await file.read()
    try:
        with tx() as con:
            r = services.import_gl(con, file.filename, data, u, entity_code, json.loads(mapping) if mapping else None)
            if not r.get("doublon"):
                services.analyse_dossier(con, r["dossier_id"], u)
        return r
    except ValueError as e:
        raise HTTPException(422, str(e))


class Scan(BaseModel):
    path: str


@app.post("/api/import/dossier-local")
def import_folder(body: Scan, request: Request, u=Depends(require("COMPTABLE"))):
    """Import en masse des GL d'un dossier du poste — uniquement depuis le poste lui-même, jamais via Internet."""
    if not is_local(request):
        raise HTTPException(403, "L'import par chemin de dossier n'est possible que depuis le poste hébergeant AkalimAudit")
    p = Path(body.path.strip().strip('"'))
    if not p.is_dir():
        raise HTTPException(400, f"Dossier introuvable : {p}")
    files = sorted(f for f in p.rglob("*") if f.suffix.lower() in services.GL_EXT and not f.name.startswith("~$"))
    # si .txt et .xlsx existent pour la même entité, préférer le .xlsx
    by_ent = {}
    for f in files:
        from app.ingestion.sage_gl import entity_from_filename
        code = entity_from_filename(f.name)
        if code not in by_ent or f.suffix.lower() == ".xlsx":
            by_ent[code] = f
    results = []
    excl = services.excluded_codes()
    for code, f in sorted(by_ent.items()):
        if code.upper() in excl:
            results.append({"fichier": f.name, "entite": code, "ok": True, "lignes": 0, "doublon": False, "exclue": True})
            continue
        try:
            with tx() as con:
                r = services.import_gl(con, f.name, f.read_bytes(), u, code)
                if not r.get("doublon"):
                    services.analyse_dossier(con, r["dossier_id"], u)
            results.append({"fichier": f.name, "entite": code, "ok": True, "lignes": r.get("lignes"), "doublon": r.get("doublon", False)})
        except Exception as e:  # noqa
            results.append({"fichier": f.name, "entite": code, "ok": False, "erreur": str(e)})
    return results


@app.post("/api/import/bank")
async def import_bank(entity_id: int = Form(...), bank_account: str | None = Form(None), file: UploadFile = File(...),
                      mapping: str | None = Form(None), u=Depends(require("COMPTABLE"))):
    data = await file.read()
    try:
        with tx() as con:
            if not bank_account:
                d = con.execute("SELECT result_json FROM dossiers WHERE entity_id=? ORDER BY id DESC LIMIT 1", (entity_id,)).fetchone()
                bank_account = (json.loads(d["result_json"] or "{}").get("compte_banque_rapproche") if d else None)
            r = services.import_bank(con, entity_id, file.filename, data, u, bank_account, json.loads(mapping) if mapping else None)
            d = con.execute("SELECT id FROM dossiers WHERE entity_id=? ORDER BY end DESC LIMIT 1", (entity_id,)).fetchone()
            if d and not r.get("doublon"):
                services.analyse_dossier(con, d["id"], u)
        return r
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.post("/api/import/tva")
async def import_tva(kind: str = Form(...), entity_id: int | None = Form(None), file: UploadFile = File(...),
                     u=Depends(require("COMPTABLE"))):
    """Injection d'un fichier de vérification TVA de l'équipe (kind=tva_equipe) ou d'une déclaration EDI (kind=tva_edi)."""
    if kind not in ("tva_equipe", "tva_edi"):
        raise HTTPException(400, "Type invalide")
    data = await file.read()
    name = Path(file.filename or "fichier").name
    if entity_id is not None:  # société choisie à l'écran : son code est ajouté au nom si le fichier ne la cite pas
        with tx() as con:
            e = con.execute("SELECT code FROM entities WHERE id=?", (entity_id,)).fetchone()
        if e and services.match_entity(name, [e["code"]]) is None:
            name = f"{Path(name).stem} {e['code']}{Path(name).suffix}"
    try:
        return services.import_one(kind, name, data, u)
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.get("/api/dossiers/{did}/tva-verifiee.xlsx")
def export_tva_verifiee(did: int, u=Depends(current_user)):
    with tx() as con:
        v = services.dossier_view(con, did)
        audit(con, u, "EXPORT_TVA_VERIFIEE", "dossier", did, v["entite"]["id"])
    return Response(exports.tva_verifiee_xlsx(v), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="TVA_verifiee_{v["entite"]["code"]}.xlsx"'})


@app.get("/api/entities/{eid}/imports")
def list_imports(eid: int, u=Depends(current_user)):
    with tx() as con:
        return [dict(r) | {"report_json": None, "rapport": json.loads(r["report_json"] or "{}")}
                for r in con.execute("SELECT * FROM imports WHERE entity_id=? ORDER BY id DESC", (eid,))]


@app.get("/api/imports/{iid}/verify")
def verify_import(iid: int, u=Depends(current_user)):
    with tx() as con:
        r = con.execute("SELECT * FROM imports WHERE id=?", (iid,)).fetchone()
        from app.storage.db import load_raw
        data = load_raw(con, r["stored_path"])
    return {"ok": hashlib.sha256(data).hexdigest() == r["sha256"], "sha256": r["sha256"]}


# ---------- Dossiers ----------
class DossierIn(BaseModel):
    label: str
    start: str
    end: str


@app.get("/api/entities/{eid}/dossiers")
def dossiers(eid: int, u=Depends(current_user)):
    with tx() as con:
        return [dict(r) | {"result_json": None} for r in con.execute("SELECT * FROM dossiers WHERE entity_id=? ORDER BY end DESC", (eid,))]


@app.post("/api/entities/{eid}/dossiers")
def new_dossier(eid: int, body: DossierIn, u=Depends(current_user)):
    with tx() as con:
        did = services.create_dossier(con, eid, body.label, body.start, body.end, u)
        if con.execute("SELECT 1 FROM imports WHERE entity_id=? AND kind='gl' AND actif=1", (eid,)).fetchone():
            services.set_step(con, did, 1, "Terminé", "GL disponible", None)
            services.analyse_dossier(con, did, u)
    return {"id": did}


@app.post("/api/dossiers/{did}/analyse")
def analyse(did: int, u=Depends(current_user)):
    try:
        with tx() as con:
            services.analyse_dossier(con, did, u)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return dossier(did, u)


@app.get("/api/dossiers/{did}")
def dossier(did: int, u=Depends(current_user)):
    with tx() as con:
        v = services.dossier_view(con, did)
    if not v:
        raise HTTPException(404, "Dossier introuvable")
    return v


class StatusIn(BaseModel):
    statut: str
    texte: str | None = None


@app.patch("/api/anomalies/{aid}")
def anomaly_status(aid: int, body: StatusIn, u=Depends(current_user)):
    if body.statut not in services.ANOMALY_TRANSITIONS[u["role"]]:
        raise HTTPException(403, f"Le rôle {u['role']} ne peut pas positionner « {body.statut} »")
    if u["role"] == "COMPTABLE" and body.statut == "Justifié par comptable" and not (body.texte or "").strip():
        raise HTTPException(400, "Justification obligatoire")
    with tx() as con:
        a = con.execute("SELECT a.*, d.entity_id FROM anomalies a JOIN dossiers d ON d.id=a.dossier_id WHERE a.id=?", (aid,)).fetchone()
        if not a:
            raise HTTPException(404)
        if u["role"] == "COMPTABLE" and a["statut"] == "Validé":
            raise HTTPException(403, "Anomalie déjà validée par le vérificateur")
        before = {"statut": a["statut"], "justification": a["justification"], "commentaire_verif": a["commentaire_verif"]}
        if u["role"] == "COMPTABLE":
            con.execute("UPDATE anomalies SET statut=?, justification=?, auto=0 WHERE id=?", (body.statut, body.texte, aid))
        else:
            con.execute("UPDATE anomalies SET statut=?, commentaire_verif=? WHERE id=?", (body.statut, body.texte, aid))
        audit(con, u, "STATUT_ANOMALIE", "anomalie", aid, a["entity_id"], before, {"statut": body.statut, "texte": body.texte, "code": a["code"]})
    return {"ok": True}


@app.patch("/api/drafts/{xid}")
def draft_status(xid: int, body: StatusIn, u=Depends(current_user)):
    if body.statut not in services.DRAFT_TRANSITIONS[u["role"]]:
        raise HTTPException(403, f"Le rôle {u['role']} ne peut pas positionner « {body.statut} »")
    with tx() as con:
        d = con.execute("SELECT x.*, d.entity_id FROM drafts x JOIN dossiers d ON d.id=x.dossier_id WHERE x.id=?", (xid,)).fetchone()
        if u["role"] == "COMPTABLE" and d["statut"] == "Validé":
            raise HTTPException(403, "Écriture déjà validée")
        con.execute("UPDATE drafts SET statut=?, commentaire=? WHERE id=?", (body.statut, body.texte, xid))
        audit(con, u, "STATUT_BROUILLARD", "brouillard", xid, d["entity_id"], {"statut": d["statut"]}, {"statut": body.statut, "texte": body.texte})
    return {"ok": True}


class DraftEdit(BaseModel):
    lignes: list[dict]
    libelle: str | None = None


@app.put("/api/drafts/{xid}")
def draft_edit(xid: int, body: DraftEdit, u=Depends(require("COMPTABLE"))):
    from decimal import Decimal
    tot = sum(Decimal(l["debit"] or "0") - Decimal(l["credit"] or "0") for l in body.lignes)
    if tot != 0:
        raise HTTPException(400, f"Écriture déséquilibrée ({tot})")
    with tx() as con:
        d = con.execute("SELECT x.*, d.entity_id FROM drafts x JOIN dossiers d ON d.id=x.dossier_id WHERE x.id=?", (xid,)).fetchone()
        if d["statut"] == "Validé":
            raise HTTPException(403, "Écriture déjà validée")
        p = json.loads(d["payload_json"])
        before = {"lignes": p["lignes"], "libelle": p["libelle"]}
        p["lignes"] = body.lignes
        if body.libelle:
            p["libelle"] = body.libelle
        p["justification"] += " · modifiée manuellement"
        con.execute("UPDATE drafts SET payload_json=?, statut='Proposé' WHERE id=?", (json.dumps(p, ensure_ascii=False), xid))
        audit(con, u, "MODIF_BROUILLARD", "brouillard", xid, d["entity_id"], before, {"lignes": body.lignes, "libelle": p["libelle"]})
    return {"ok": True}


@app.patch("/api/dossiers/{did}/checklist/{step}")
def checklist(did: int, step: int, body: StatusIn, u=Depends(require("COMPTABLE", "VERIFICATEUR"))):
    n = len(load_rules()["checklist"])
    if step == n and u["role"] != "VERIFICATEUR":
        raise HTTPException(403, "Le visa final est réservé au vérificateur")
    if body.statut == "Visé" and u["role"] != "VERIFICATEUR":
        raise HTTPException(403, "Le visa est réservé au vérificateur")
    with tx() as con:
        if step == n and body.statut in ("Terminé", "Visé"):
            crit = con.execute("SELECT COUNT(*) n FROM anomalies WHERE dossier_id=? AND present=1 AND criticite='Élevée' AND statut IN ('Ouvert','Complément demandé')", (did,)).fetchone()["n"]
            if crit:
                raise HTTPException(409, f"{crit} anomalie(s) critique(s) encore ouvertes — visa impossible")
        services.set_step(con, did, step, body.statut, body.texte, u)
    return {"ok": True}


# ---------- Estimations ----------
class EstIn(BaseModel):
    type: str
    libelle: str
    compte: str
    montant: str
    date: str
    expiration: str | None = None
    statut: str = "Active"


@app.post("/api/entities/{eid}/estimations")
def add_est(eid: int, body: EstIn, u=Depends(require("COMPTABLE"))):
    if not body.compte[:1] in "67":
        raise HTTPException(400, "Le compte cible doit être un compte de charges (6) ou de produits (7)")
    with tx() as con:
        cur = con.execute("INSERT INTO estimations(entity_id,type,libelle,compte,montant,date,expiration,statut,created_by,created) VALUES(?,?,?,?,?,?,?,?,?,?)",
                          (eid, body.type, body.libelle, body.compte, body.montant, body.date, body.expiration, body.statut, u["username"], now()))
        audit(con, u, "AJOUT_ESTIMATION", "estimation", cur.lastrowid, eid, after=body.model_dump())
    return {"id": cur.lastrowid}


@app.put("/api/estimations/{xid}")
def edit_est(xid: int, body: EstIn, u=Depends(require("COMPTABLE"))):
    with tx() as con:
        b = row(con.execute("SELECT * FROM estimations WHERE id=?", (xid,)).fetchone())
        con.execute("UPDATE estimations SET type=?,libelle=?,compte=?,montant=?,date=?,expiration=?,statut=? WHERE id=?",
                    (body.type, body.libelle, body.compte, body.montant, body.date, body.expiration, body.statut, xid))
        audit(con, u, "MODIF_ESTIMATION", "estimation", xid, b["entity_id"], b, body.model_dump())
    return {"ok": True}


# ---------- Règles récurrentes ----------
class RuleIn(BaseModel):
    entity_id: int | None = None
    type: str
    code: str | None = None
    motif: str
    justification: str | None = None
    compte: str | None = None
    libelle: str | None = None
    confiance: float = 0.9
    actif: bool = True


@app.get("/api/rules")
def list_rules(entity_id: int | None = None, u=Depends(current_user)):
    with tx() as con:
        return [dict(r) for r in con.execute("SELECT * FROM rules WHERE ? IS NULL OR entity_id IS NULL OR entity_id=? ORDER BY id DESC", (entity_id, entity_id))]


@app.post("/api/rules")
def add_rule(body: RuleIn, u=Depends(require("COMPTABLE"))):
    import re
    try:
        re.compile(body.motif)
    except re.error as e:
        raise HTTPException(400, f"Motif invalide : {e}")
    with tx() as con:
        cur = con.execute("INSERT INTO rules(entity_id,type,code,motif,justification,compte,libelle,confiance,actif,created_by,created) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                          (body.entity_id, body.type, body.code, body.motif, body.justification, body.compte, body.libelle, body.confiance,
                           int(body.actif), u["username"], now()))
        audit(con, u, "AJOUT_REGLE", "regle", cur.lastrowid, body.entity_id, after=body.model_dump())
    return {"id": cur.lastrowid}


@app.patch("/api/rules/{rid}")
def toggle_rule(rid: int, body: StatusIn, u=Depends(current_user)):
    with tx() as con:
        b = row(con.execute("SELECT * FROM rules WHERE id=?", (rid,)).fetchone())
        con.execute("UPDATE rules SET actif=? WHERE id=?", (1 if body.statut == "actif" else 0, rid))
        audit(con, u, "STATUT_REGLE", "regle", rid, b["entity_id"], {"actif": b["actif"]}, {"actif": body.statut})
    return {"ok": True}


# ---------- Configuration ----------
@app.get("/api/config")
def get_config(u=Depends(current_user)):
    r = load_rules()
    return {"rules": r, "hash": rules_hash(r)}


@app.put("/api/config")
def put_config(body: dict, u=Depends(require("VERIFICATEUR", "ADMIN"))):
    before = load_rules()
    for k in ("tva", "loi_69_21", "banque", "cpc", "completude", "checklist"):
        if k not in body:
            raise HTTPException(400, f"Section « {k} » manquante")
    save_rules(body)
    with tx() as con:
        audit(con, u, "MODIF_CONFIG", "config", rules_hash(body), None, {"hash": rules_hash(before), "version": before.get("version")},
              {"hash": rules_hash(body), "version": body.get("version"), "loi_69_21": body["loi_69_21"], "tva": body["tva"]})
    return {"ok": True, "hash": rules_hash(body)}


# ---------- Audit ----------
@app.get("/api/audit")
def get_audit(entity_id: int | None = None, limit: int = 300, u=Depends(current_user)):
    with tx() as con:
        if entity_id is None:
            q, p = "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,)
        else:
            q, p = "SELECT * FROM audit_log WHERE entity_id=? ORDER BY id DESC LIMIT ?", (entity_id, limit)
        rows = [dict(r) for r in con.execute(q, p)]
        chain = verify_audit_chain(con)
    return {"rows": rows, "integrite": chain}


# ---------- Déclarations de TVA déposées & catalogue des contrôles ----------
class DeclIn(BaseModel):
    mois: str
    tva_due: str | None = None
    credit: str | None = None


@app.get("/api/entities/{eid}/tva-declarations")
def get_decl(eid: int, u=Depends(current_user)):
    with tx() as con:
        return [dict(r) for r in con.execute("SELECT * FROM tva_declarations WHERE entity_id=? ORDER BY mois", (eid,))]


@app.put("/api/entities/{eid}/tva-declarations")
def put_decl(eid: int, body: list[DeclIn], u=Depends(require("COMPTABLE", "VERIFICATEUR"))):
    import re as _re
    from decimal import Decimal, InvalidOperation
    with tx() as con:
        for d in body:
            if not _re.fullmatch(r"\d{4}-\d{2}", d.mois):
                raise HTTPException(400, f"Mois invalide : {d.mois}")
            vals = []
            for v in (d.tva_due, d.credit):
                v = (v or "").replace(" ", "").replace(",", ".")
                try:
                    vals.append(str(Decimal(v)) if v else None)
                except InvalidOperation:
                    raise HTTPException(400, f"Montant invalide pour {d.mois}")
            if vals == [None, None]:
                con.execute("DELETE FROM tva_declarations WHERE entity_id=? AND mois=?", (eid, d.mois))
            else:
                con.execute("INSERT OR REPLACE INTO tva_declarations VALUES(?,?,?,?,?,?)", (eid, d.mois, vals[0], vals[1], u["username"], now()))
        audit(con, u, "SAISIE_DECLARATIONS_TVA", "entity", eid, eid, after=[d.model_dump() for d in body])
        did = con.execute("SELECT id FROM dossiers WHERE entity_id=? ORDER BY end DESC LIMIT 1", (eid,)).fetchone()
        if did:
            services.analyse_dossier(con, did["id"], u)
    return {"ok": True}


@app.get("/api/catalogue")
def catalogue(u=Depends(current_user)):
    from app.engines.catalogue import C, PAGES
    return {"pages": PAGES, "controles": {k: {"titre": v[0], "page": v[1], "pourquoi": v[2], "que_faire": v[3]} for k, v in C.items()}}


# ---------- Échéanciers & relances ----------
@app.get("/api/dossiers/{did}/echeancier")
def echeancier(did: int, side: str = "clients", ref: str | None = None, u=Depends(current_user)):
    if side not in ("clients", "fournisseurs"):
        raise HTTPException(400, "side = clients | fournisseurs")
    with tx() as con:
        return services.echeancier_for(con, did, side, date.fromisoformat(ref) if ref else None)


class RelanceIn(BaseModel):
    side: str
    compte: str
    lignes: list[int] = []
    canal: str = "Email"
    note: str | None = None


@app.post("/api/entities/{eid}/relances")
def add_relance(eid: int, body: RelanceIn, u=Depends(current_user)):
    ts = now()
    with tx() as con:
        for l in (body.lignes or [None]):
            con.execute("INSERT INTO relances(entity_id,side,compte,ligne,date,canal,note,username,created) VALUES(?,?,?,?,?,?,?,?,?)",
                        (eid, body.side, body.compte, l, date.today().isoformat(), body.canal, body.note, u["username"], ts))
        audit(con, u, "RELANCE", "tiers", body.compte, eid, after=body.model_dump())
    return {"ok": True}


@app.get("/api/dossiers/{did}/relance-texte")
def relance_text(did: int, side: str, compte: str, u=Depends(current_user)):
    from app.engines.echeancier import reminder_text
    with tx() as con:
        e = services.echeancier_for(con, did, side)
        ent = con.execute("SELECT e.code FROM dossiers d JOIN entities e ON e.id=d.entity_id WHERE d.id=?", (did,)).fetchone()["code"]
    items = [i for i in e["factures"] if i["compte"] == compte and (i["jours"] > 0 or i["rappel_du"])] or [i for i in e["factures"] if i["compte"] == compte]
    tiers = items[0]["tiers"] if items else compte
    return {"tiers": tiers, "texte": reminder_text(side, tiers, items, ent), "lignes": [i["ligne"] for i in items]}


@app.get("/api/rappels")
def rappels(u=Depends(current_user)):
    out = []
    excl = services.excluded_codes()
    with tx() as con:
        for e in con.execute("SELECT * FROM entities ORDER BY code"):
            if e["code"].upper() in excl:
                continue
            d = con.execute("SELECT id FROM dossiers WHERE entity_id=? ORDER BY end DESC, id DESC LIMIT 1", (e["id"],)).fetchone()
            if not d:
                continue
            for side in ("clients", "fournisseurs"):
                x = services.echeancier_for(con, d["id"], side)
                if x["resume"]["nb_rappels"]:
                    out.append({"entity_id": e["id"], "code": e["code"], "dossier_id": d["id"], "side": side, **x["resume"],
                                "top": x["rappels"][:3]})
    return out


@app.get("/api/import-auto")
def auto_status(u=Depends(current_user)):
    with tx() as con:
        r = con.execute("SELECT value FROM settings WHERE key='import_auto'").fetchone()
    cfg = load_rules().get("import_auto", {})
    return {"config": cfg, "dernier": json.loads(r["value"]) if r else None,
            "dossiers": [str((ROOT / d).resolve()) for d in cfg.get("dossiers", [])]}


@app.post("/api/import-auto")
def auto_run(u=Depends(require("COMPTABLE", "ADMIN"))):
    return services.auto_import(load_rules(), u)


# ---------- Synchronisation depuis le poste (hébergement cloud) ----------
def _sync_auth(x_sync_token: str | None):
    """Jeton du poste : variable AKALIM_SYNC_TOKEN, ou empreinte SHA-256 enregistrée en base (settings.sync_token_sha256)."""
    import hmac
    tok = os.environ.get("AKALIM_SYNC_TOKEN", "")
    with tx() as con:
        r = con.execute("SELECT value FROM settings WHERE key='sync_token_sha256'").fetchone()
    if len(tok) < 32 and not r:
        raise HTTPException(404, "Synchronisation non activée")
    given = (x_sync_token or "").encode()
    ok = bool(given) and ((len(tok) >= 32 and hmac.compare_digest(given, tok.encode())) or
                          (r is not None and hmac.compare_digest(hashlib.sha256(given).hexdigest(), r["value"])))
    if not ok:
        raise HTTPException(401, "Jeton de synchronisation invalide")


# Relevés PDF scannés reçus par la synchronisation : convertis (OCR) en tâche de fond, un à la fois, pour ne pas
# bloquer la requête (plusieurs minutes sur un petit serveur).
_OCR_QUEUE: "list[tuple[str, bytes]]" = []
_OCR_PENDING: dict[str, str] = {}
_OCR_LOCK = threading.Lock()
_OCR_LAST: list = []


def _ocr_worker():
    while True:
        with _OCR_LOCK:
            job = _OCR_QUEUE.pop(0) if _OCR_QUEUE else None
        if job is None:
            return
        name, data = job
        sha = hashlib.sha256(data).hexdigest()
        try:
            r = services.import_one("bank", name, data, None, None)
            _OCR_LAST.append({"fichier": name, "ok": True, **{k: v for k, v in r.items() if k != "fichier"}})
        except Exception as e:  # noqa: BLE001 — l'erreur est restituée à l'écran Imports
            _OCR_LAST.append({"fichier": name, "ok": False, "erreur": str(e)[:300]})
        finally:
            _OCR_PENDING.pop(sha, None)
            del _OCR_LAST[:-50]


def _enqueue_ocr(name: str, data: bytes) -> dict:
    sha = hashlib.sha256(data).hexdigest()
    with _OCR_LOCK:
        if sha in _OCR_PENDING:
            return {"fichier": name, "en_cours": True}
        start = not _OCR_PENDING
        _OCR_PENDING[sha] = name
        _OCR_QUEUE.append((name, data))
    if start:
        threading.Thread(target=_ocr_worker, daemon=True, name="ocr-releves").start()
    return {"fichier": name, "en_cours": True, "message": "Relevé scanné : conversion automatique en cours"}


@app.get("/api/conversion-releves")
def conversion_status(u=Depends(current_user)):
    from app.ingestion import releve_ocr
    return {"disponible": releve_ocr.available(), "en_cours": sorted(_OCR_PENDING.values()), "derniers": _OCR_LAST[::-1]}


@app.get("/api/sync/known")
def sync_known(x_sync_token: str | None = Header(None)):
    _sync_auth(x_sync_token)
    with tx() as con:
        return {"sha256": sorted({r["sha256"] for r in con.execute("SELECT sha256 FROM imports")}
                                 | {r["sha256"] for r in con.execute("SELECT sha256 FROM tva_sources")} | set(_OCR_PENDING)),
                "entites_exclues": sorted(services.excluded_codes())}


@app.post("/api/sync/upload")
async def sync_upload(file: UploadFile = File(...), kind: str = Form(...), code: str | None = Form(None),
                      x_sync_token: str | None = Header(None)):
    _sync_auth(x_sync_token)
    if kind not in ("gl", "bank", "tva_equipe", "tva_edi"):
        raise HTTPException(400, "Type de fichier invalide")
    data = await file.read()
    name = Path(file.filename or "fichier").name
    if kind == "bank" and name.lower().endswith(".pdf"):
        import tempfile
        from app.ingestion import releve_ocr
        with tempfile.NamedTemporaryFile(suffix=".pdf") as t:
            t.write(data)
            t.flush()
            scanned = releve_ocr.native_words(Path(t.name)) is None
        if scanned:
            if not releve_ocr.available():
                raise HTTPException(422, "Relevé PDF scanné : conversion automatique non installée sur ce serveur — déposer la version Excel")
            return _enqueue_ocr(name, data)
    try:
        return services.import_one(kind, name, data, None, code)
    except ValueError as e:
        raise HTTPException(422, str(e))


class SyncDone(BaseModel):
    fichiers_vus: int = 0
    importes: list = []
    ignores: int = 0
    erreurs: list = []


@app.post("/api/sync/done")
def sync_done(body: SyncDone, x_sync_token: str | None = Header(None)):
    _sync_auth(x_sync_token)
    services.record_import_run({"date": now(), **body.model_dump()}, None, "synchro_poste")
    return {"ok": True}


# ---------- Exports ----------
@app.get("/api/dossiers/{did}/export.xlsx")
def export_xlsx(did: int, u=Depends(current_user)):
    with tx() as con:
        v = services.dossier_view(con, did)
        v["echeanciers"] = {s: services.echeancier_for(con, did, s) for s in ("clients", "fournisseurs")}
        aud = [dict(r) for r in con.execute("SELECT * FROM audit_log WHERE entity_id=? ORDER BY id", (v["entite"]["id"],))]
        audit(con, u, "EXPORT_EXCEL", "dossier", did, v["entite"]["id"])
    name = f"AkalimAudit_{v['entite']['code']}_{v['dossier']['label'].replace(' ', '_')}.xlsx"
    return Response(exports.excel_pack(v, aud), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/api/dossiers/{did}/synthese.pdf")
def export_pdf(did: int, u=Depends(current_user)):
    with tx() as con:
        v = services.dossier_view(con, did)
        audit(con, u, "EXPORT_PDF", "dossier", did, v["entite"]["id"])
    return Response(exports.pdf_summary(v), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="Synthese_{v["entite"]["code"]}.pdf"'})


@app.get("/api/dossiers/{did}/brouillard.csv")
def export_draft(did: int, u=Depends(current_user)):
    with tx() as con:
        v = services.dossier_view(con, did)
        n = sum(1 for d in v["brouillard"] if d["statut"] == "Validé")
        audit(con, u, "EXPORT_BROUILLARD", "dossier", did, v["entite"]["id"], after={"ecritures_validees": n})
    return Response(exports.draft_csv(v), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="Brouillard_{v["entite"]["code"]}.csv"'})


@app.get("/api/dossiers/{did}/loi6921/trimestre")
def quarter(did: int, annee: int, trimestre: int, u=Depends(current_user)):
    from app.engines.loi6921 import quarterly_statement
    with tx() as con:
        v = services.dossier_view(con, did)
    rows = v["resultat"]["loi6921"]["fournisseurs"]["rows"]
    return quarterly_statement(rows, annee, trimestre, load_rules())


# ---------- Web ----------
app.mount("/static", StaticFiles(directory=WEB), name="static")


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


@app.exception_handler(Exception)
async def err(request, exc):
    import logging
    logging.getLogger("akalimaudit").exception("Erreur interne sur %s", request.url.path)
    return JSONResponse({"detail": "Erreur interne — consultez le journal du serveur"}, status_code=500)
