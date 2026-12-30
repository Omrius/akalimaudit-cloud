"""Stockage SQLite : schéma, accès, journal d'audit immuable."""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from app.core.config import ROOT

DATA_DIR = Path(os.environ.get("COMPTA_DATA_DIR", ROOT / "data"))
def _db_url() -> str:
    """Adresse PostgreSQL tolérante aux copier-coller (guillemets, espaces, « psql '...' », « DATABASE_URL=... »)."""
    import re
    raw = os.environ.get("DATABASE_URL", "")
    m = re.search(r"postgres(?:ql)?://[^\s'\"]+", raw)
    return m.group(0) if m else ""


DATABASE_URL = _db_url()
IS_PG = bool(DATABASE_URL)
DB_PATH = DATA_DIR / "plateforme.sqlite"
RAW_DIR = DATA_DIR / "raw"

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, nom TEXT, role TEXT NOT NULL CHECK(role IN ('ADMIN','COMPTABLE','VERIFICATEUR')),
  salt TEXT NOT NULL, pwd_hash TEXT NOT NULL, actif INTEGER DEFAULT 1, must_change INTEGER DEFAULT 0, failed INTEGER DEFAULT 0,
  locked_until TEXT, created TEXT, last_login TEXT, pwd_changed TEXT);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id), created TEXT, last_seen TEXT, ip TEXT, ua TEXT);
CREATE TABLE IF NOT EXISTS login_attempts(ip TEXT, ts TEXT, ok INTEGER);
CREATE TABLE IF NOT EXISTS entities(
  id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL, nom TEXT, ca_ht TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS imports(
  id INTEGER PRIMARY KEY, entity_id INTEGER REFERENCES entities(id), kind TEXT CHECK(kind IN ('gl','bank')),
  filename TEXT, sha256 TEXT, size INTEGER, stored_path TEXT, imported_at TEXT, user_id INTEGER,
  report_json TEXT, bank_account TEXT, actif INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS entries(
  import_id INTEGER REFERENCES imports(id), line_no INTEGER, account TEXT, date TEXT, journal TEXT, piece TEXT,
  libelle TEXT, lettrage TEXT, debit TEXT, credit TEXT, date_piece TEXT, date_echeance TEXT, account_label TEXT);
CREATE INDEX IF NOT EXISTS ix_entries_imp ON entries(import_id);
CREATE TABLE IF NOT EXISTS bank_lines(
  import_id INTEGER REFERENCES imports(id), line_no INTEGER, date_operation TEXT, date_valeur TEXT, libelle TEXT,
  debit TEXT, credit TEXT, solde TEXT, reference TEXT);
CREATE TABLE IF NOT EXISTS dossiers(
  id INTEGER PRIMARY KEY, entity_id INTEGER REFERENCES entities(id), label TEXT, start TEXT, end TEXT, created TEXT,
  last_run TEXT, result_json TEXT, rules_version TEXT, UNIQUE(entity_id, label));
CREATE TABLE IF NOT EXISTS anomalies(
  id INTEGER PRIMARY KEY, dossier_id INTEGER REFERENCES dossiers(id), fingerprint TEXT, code TEXT, categorie TEXT,
  criticite TEXT, message TEXT, details_json TEXT, statut TEXT DEFAULT 'Ouvert', justification TEXT, auto INTEGER DEFAULT 0,
  commentaire_verif TEXT, first_seen TEXT, last_seen TEXT, present INTEGER DEFAULT 1, UNIQUE(dossier_id, fingerprint));
CREATE TABLE IF NOT EXISTS drafts(
  id INTEGER PRIMARY KEY, dossier_id INTEGER REFERENCES dossiers(id), fingerprint TEXT, payload_json TEXT,
  statut TEXT DEFAULT 'Proposé', commentaire TEXT, present INTEGER DEFAULT 1, UNIQUE(dossier_id, fingerprint));
CREATE TABLE IF NOT EXISTS estimations(
  id INTEGER PRIMARY KEY, entity_id INTEGER REFERENCES entities(id), type TEXT, libelle TEXT, compte TEXT, montant TEXT,
  date TEXT, expiration TEXT, statut TEXT DEFAULT 'Active', created_by TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS rules(
  id INTEGER PRIMARY KEY, entity_id INTEGER, type TEXT CHECK(type IN ('justification','brouillard')), code TEXT,
  motif TEXT NOT NULL, justification TEXT, compte TEXT, libelle TEXT, confiance REAL DEFAULT 0.9, actif INTEGER DEFAULT 1,
  created_by TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS checklist(
  dossier_id INTEGER REFERENCES dossiers(id), step INTEGER, label TEXT, statut TEXT DEFAULT 'À faire',
  commentaire TEXT, updated_by TEXT, updated_at TEXT, PRIMARY KEY(dossier_id, step));
CREATE TABLE IF NOT EXISTS relances(
  id INTEGER PRIMARY KEY, entity_id INTEGER REFERENCES entities(id), side TEXT, compte TEXT, ligne INTEGER, date TEXT,
  canal TEXT, note TEXT, username TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS tva_declarations(entity_id INTEGER REFERENCES entities(id), mois TEXT, tva_due TEXT, credit TEXT,
  saisi_par TEXT, saisi_le TEXT, PRIMARY KEY(entity_id, mois));
CREATE TABLE IF NOT EXISTS mapping_profiles(signature TEXT PRIMARY KEY, kind TEXT, mapping_json TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS tva_sources(
  id INTEGER PRIMARY KEY AUTOINCREMENT, entity_id INTEGER REFERENCES entities(id), source TEXT, periode TEXT,
  complement INTEGER DEFAULT 0, filename TEXT, sha256 TEXT, stored_path TEXT, rang INTEGER, imported_at TEXT,
  user_id INTEGER, resume_json TEXT, lignes_json TEXT, actif INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, username TEXT, role TEXT, action TEXT NOT NULL,
  object_type TEXT, object_id TEXT, entity_id INTEGER, before_json TEXT, after_json TEXT, prev_hash TEXT, hash TEXT);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log BEGIN SELECT RAISE(ABORT, 'audit_log est immuable'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log BEGIN SELECT RAISE(ABORT, 'audit_log est immuable'); END;
"""


def now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def connect():
    if IS_PG:
        from app.storage.pg import Connection, pool
        return Connection(pool(DATABASE_URL))
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
    con.row_factory = sqlite3.Row
    return con


@contextmanager
def tx():
    con = connect()
    try:
        if not IS_PG:
            con.execute("PRAGMA foreign_keys=ON")
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def _migrate(con) -> None:
    """Mise à niveau des bases créées par les versions précédentes (rôle ADMIN, sessions hachées)."""
    row_ = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'").fetchone()
    if row_ and "ADMIN" not in row_[0]:
        con.executescript("""
          PRAGMA foreign_keys=OFF;
          ALTER TABLE users RENAME TO users_old;
          CREATE TABLE users(
            id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, nom TEXT, role TEXT NOT NULL CHECK(role IN ('ADMIN','COMPTABLE','VERIFICATEUR')),
            salt TEXT NOT NULL, pwd_hash TEXT NOT NULL, actif INTEGER DEFAULT 1, must_change INTEGER DEFAULT 0, failed INTEGER DEFAULT 0,
            locked_until TEXT, created TEXT, last_login TEXT, pwd_changed TEXT);
          INSERT INTO users(id,username,nom,role,salt,pwd_hash,actif) SELECT id,username,nom,role,salt,pwd_hash,actif FROM users_old;
          DROP TABLE users_old;
          PRAGMA foreign_keys=ON;""")
    cols = [r[1] for r in con.execute("PRAGMA table_info(sessions)")]
    if cols and "token_hash" not in cols:
        con.executescript("DROP TABLE sessions; CREATE TABLE sessions(token_hash TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id), "
                          "created TEXT, last_seen TEXT, ip TEXT, ua TEXT);")


def apply_users_init(con) -> list[str]:
    """Applique data/users_init.json (empreintes uniquement, jamais de mot de passe en clair) puis le supprime."""
    from app.security import hash_password  # noqa
    p = DATA_DIR / "users_init.json"
    if not p.exists():
        return []
    users = json.loads(p.read_text(encoding="utf-8"))
    done = []
    for u in users:
        ex = con.execute("SELECT id FROM users WHERE username=?", (u["username"],)).fetchone()
        if ex:
            con.execute("UPDATE users SET nom=?, role=?, salt=?, pwd_hash=?, actif=1, must_change=?, failed=0, locked_until=NULL, pwd_changed=? WHERE id=?",
                        (u["nom"], u["role"], u["salt"], u["pwd_hash"], int(u.get("must_change", 1)), now(), ex["id"]))
            con.execute("DELETE FROM sessions WHERE user_id=?", (ex["id"],))
        else:
            con.execute("INSERT INTO users(username,nom,role,salt,pwd_hash,must_change,created,pwd_changed) VALUES(?,?,?,?,?,?,?,?)",
                        (u["username"], u["nom"], u["role"], u["salt"], u["pwd_hash"], int(u.get("must_change", 1)), now(), now()))
        done.append(u["username"])
    audit(con, None, "INIT_COMPTES", "users", ",".join(done), after={"comptes": done})
    con.commit()
    try:
        p.unlink()
    except OSError:
        p.rename(p.with_suffix(".applied"))
    return done


def _reset_admin_from_env(con) -> None:
    """Secours : AKALIM_RESET_ADMIN_PASSWORD (saisi par l'administrateur dans l'hébergeur, jamais versionné) remplace le
    mot de passe du compte « admin » au démarrage, avec changement obligatoire à la première connexion.
    Appliqué une seule fois par valeur : les redémarrages suivants ne touchent plus au mot de passe. Pour une nouvelle
    réinitialisation, saisir une autre valeur."""
    from app.security import hash_password
    pwd = os.environ.get("AKALIM_RESET_ADMIN_PASSWORD", "").strip()
    if not pwd:
        return
    import hashlib
    mark = hashlib.sha256(("akalim-reset:" + pwd).encode()).hexdigest()
    done = con.execute("SELECT value FROM settings WHERE key='admin_reset_sha256'").fetchone()
    if done and done["value"] == mark:
        return  # déjà appliqué : un redémarrage n'écrase plus le mot de passe choisi ensuite
    salt, h = hash_password(pwd)
    ex = con.execute("SELECT id FROM users WHERE username='admin'").fetchone()
    if ex:
        con.execute("UPDATE users SET role='ADMIN', salt=?, pwd_hash=?, actif=1, must_change=1, failed=0, locked_until=NULL, pwd_changed=? "
                    "WHERE id=?", (salt, h, now(), ex["id"]))
        con.execute("DELETE FROM sessions WHERE user_id=?", (ex["id"],))
    else:
        con.execute("INSERT INTO users(username,nom,role,salt,pwd_hash,must_change,created,pwd_changed) "
                    "VALUES('admin','Administrateur','ADMIN',?,?,1,?,?)", (salt, h, now(), now()))
    con.execute("INSERT OR REPLACE INTO settings VALUES('admin_reset_sha256', ?)", (mark,))
    audit(con, None, "REINITIALISATION_ADMIN", "user", "admin", after={"source": "variable d'environnement"})
    con.commit()
    print("[AkalimAudit] mot de passe du compte admin réinitialisé (changement obligatoire à la connexion) — "
          "retirez AKALIM_RESET_ADMIN_PASSWORD", flush=True)


def init_db() -> None:
    from app.security import generate_password, hash_password, verify_password
    con = connect()
    if IS_PG:
        from app.storage.pg import SCHEMA_PG
        con.executescript("SELECT pg_advisory_xact_lock(4242);" + SCHEMA_PG)
        con.commit()
    else:
        con.executescript(SCHEMA.split("CREATE TABLE IF NOT EXISTS users", 1)[0])
        _migrate(con)
        con.executescript(SCHEMA)
    apply_users_init(con)
    _reset_admin_from_env(con)
    demo = os.environ.get("AKALIM_DEMO_USERS") == "1"
    if not con.execute("SELECT 1 FROM users").fetchone():
        if demo:  # tests automatisés uniquement
            for u, nom, role in (("comptable", "Comptable", "COMPTABLE"), ("verificateur", "Vérificateur", "VERIFICATEUR"), ("admin", "Administrateur", "ADMIN")):
                salt, h = hash_password(u + "-Demo#2026", iterations=1000)
                con.execute("INSERT INTO users(username,nom,role,salt,pwd_hash,created) VALUES(?,?,?,?,?,?)", (u, nom, role, salt, h, now()))
        else:  # première installation : un administrateur, mot de passe aléatoire déposé localement
            pwd = generate_password()
            salt, h = hash_password(pwd)
            con.execute("INSERT INTO users(username,nom,role,salt,pwd_hash,must_change,created) VALUES('admin','Administrateur','ADMIN',?,?,1,?)", (salt, h, now()))
            (DATA_DIR / "MOT_DE_PASSE_ADMIN_INITIAL.txt").write_text(
                f"Identifiant : admin\nMot de passe provisoire : {pwd}\nÀ changer à la première connexion, puis supprimez ce fichier.\n", encoding="utf-8")
    # Sécurité : tout compte dont le mot de passe est égal à l'identifiant (anciens comptes de démonstration) est désactivé.
    if not demo:
        for u in con.execute("SELECT id, username, salt, pwd_hash FROM users WHERE actif=1").fetchall():
            if verify_password(u["username"], u["salt"], u["pwd_hash"]):
                con.execute("UPDATE users SET actif=0 WHERE id=?", (u["id"],))
                con.execute("DELETE FROM sessions WHERE user_id=?", (u["id"],))
                audit(con, None, "DESACTIVATION_COMPTE_FAIBLE", "user", u["id"], after={"username": u["username"]})
    con.commit()
    con.close()


def audit(con, user: dict | None, action: str, object_type: str = "", object_id="", entity_id=None,
          before=None, after=None) -> None:
    """Ajoute une trace chaînée par hash (toute altération casse la chaîne)."""
    prev = con.execute("SELECT hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    prev_hash = prev["hash"] if prev else ""
    ts = now()
    b = json.dumps(before, ensure_ascii=False, default=str) if before is not None else None
    a = json.dumps(after, ensure_ascii=False, default=str) if after is not None else None
    payload = "|".join(str(x) for x in (prev_hash, ts, user and user["username"], action, object_type, object_id, entity_id, b, a))
    h = hashlib.sha256(payload.encode()).hexdigest()
    con.execute("INSERT INTO audit_log(ts,username,role,action,object_type,object_id,entity_id,before_json,after_json,prev_hash,hash) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (ts, user and user["username"], user and user["role"], action, object_type, str(object_id), entity_id, b, a, prev_hash, h))


def verify_audit_chain(con) -> dict:
    prev_hash = ""
    n = 0
    for r in con.execute("SELECT * FROM audit_log ORDER BY id"):
        payload = "|".join(str(x) for x in (prev_hash, r["ts"], r["username"], r["action"], r["object_type"], r["object_id"],
                                            r["entity_id"], r["before_json"], r["after_json"]))
        if r["prev_hash"] != prev_hash or hashlib.sha256(payload.encode()).hexdigest() != r["hash"]:
            return {"ok": False, "rompue_a": r["id"], "verifiees": n}
        prev_hash = r["hash"]
        n += 1
    return {"ok": True, "verifiees": n}


def store_raw(data: bytes, filename: str, con=None) -> tuple[str, str]:
    """Conserve le fichier importé à l'identique (disque en local, table raw_files en hébergement cloud)."""
    sha = hashlib.sha256(data).hexdigest()
    if IS_PG:
        own = con is None
        c = con or connect()
        try:
            c.execute("INSERT OR IGNORE INTO raw_files VALUES(?,?,?,?)", (sha, Path(filename).name, data, now()))
            if own:
                c.commit()
        finally:
            if own:
                c.close()
        return sha, f"db:{sha}"
    p = RAW_DIR / f"{sha[:16]}_{Path(filename).name}"
    if not p.exists():
        p.write_bytes(data)
        try:
            os.chmod(p, 0o444)
        except OSError:
            pass
    return sha, str(p)


def load_raw(con, stored_path: str) -> bytes:
    if stored_path.startswith("db:"):
        r = con.execute("SELECT data FROM raw_files WHERE sha256=?", (stored_path[3:],)).fetchone()
        return bytes(r["data"]) if r else b""
    return Path(stored_path).read_bytes()


def row(r) -> dict | None:
    return dict(r) if r is not None else None
