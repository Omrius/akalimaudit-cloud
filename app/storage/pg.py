"""Adaptateur PostgreSQL (hébergement cloud) exposant l'interface sqlite3 utilisée par l'application.

Le code applicatif écrit du SQL SQLite (paramètres `?`, `INSERT OR REPLACE`, `cursor.lastrowid`) ; cet adaptateur
le traduit pour PostgreSQL. Les montants restent stockés en TEXT (Decimal sérialisé) : aucun calcul n'est délégué
à la base."""
from __future__ import annotations

import re

import psycopg
from psycopg_pool import ConnectionPool

# Tables dotées d'une clé `id` auto-incrémentée : un INSERT y renvoie l'identifiant (cursor.lastrowid).
ID_TABLES = {"users", "entities", "imports", "dossiers", "anomalies", "drafts", "estimations", "rules", "relances", "audit_log"}
# Clés des tables mises à jour par `INSERT OR REPLACE`.
UPSERT = {"raw_files": (("sha256",), ()), "settings": (("key",), ("value",)),
          "tva_declarations": (("entity_id", "mois"), ("tva_due", "credit", "saisi_par", "saisi_le"))}

_ins = re.compile(r"^\s*INSERT\s+(OR\s+(REPLACE|IGNORE)\s+)?INTO\s+(\w+)", re.I)


def translate(sql: str, params: bool = True) -> str:
    if params:
        sql = sql.replace("%", "%%").replace("?", "%s").replace("%s IS NULL", "%s::text IS NULL")
    sql = re.sub(r'(?<!["\w])end(?!["\w])', '"end"', sql)  # colonne dossiers.end (mot réservé)
    m = _ins.match(sql)
    if m and m.group(1):
        table = m.group(3)
        sql = _ins.sub(f"INSERT INTO {table}", sql, count=1)
        if m.group(2).upper() == "IGNORE":
            sql += " ON CONFLICT DO NOTHING"
        else:
            keys, cols = UPSERT[table]
            sql += f" ON CONFLICT ({', '.join(keys)}) DO UPDATE SET " + ", ".join(f"{c}=EXCLUDED.{c}" for c in cols)
    return sql


class Row(tuple):
    """Ligne accessible par nom ou par position, convertible en dict (comme sqlite3.Row)."""
    __slots__ = ()
    _keys: tuple = ()

    def __new__(cls, keys, values):
        r = super().__new__(cls, values)
        return r

    def __getitem__(self, k):
        if isinstance(k, str):
            try:
                return tuple.__getitem__(self, self._map[k])
            except KeyError:
                raise IndexError(f"Colonne inconnue : {k}") from None
        return tuple.__getitem__(self, k)

    def keys(self):
        return list(self._names)


def _row_factory(cursor):
    desc = cursor.description
    if desc is None:
        return None
    names = tuple(d.name for d in desc)
    cls = type("Row", (Row,), {"_names": names, "_map": {n: i for i, n in enumerate(names)}})
    return lambda values: cls(names, values)


class Cursor:
    def __init__(self, cur, lastrowid=None):
        self._c, self.lastrowid = cur, lastrowid

    def fetchone(self):
        return self._c.fetchone() if self._c.description else None

    def fetchall(self):
        return self._c.fetchall() if self._c.description else []

    def __iter__(self):
        return iter(self.fetchall())

    @property
    def rowcount(self):
        return self._c.rowcount


class Connection:
    def __init__(self, pool: ConnectionPool):
        self._pool = pool
        self._con = pool.getconn()
        self._con.row_factory = _row_factory
        self.row_factory = None

    def execute(self, sql, params=()):
        q = translate(sql, bool(params))
        m = _ins.match(sql)
        want_id = bool(m and m.group(3).lower() in ID_TABLES and "RETURNING" not in q.upper() and "ON CONFLICT" not in q)
        if want_id:
            q += " RETURNING id"
        cur = self._con.cursor()
        cur.execute(q, tuple(params) if params else None)
        lid = cur.fetchone()[0] if want_id else None
        return Cursor(cur, lid)

    def executemany(self, sql, seq):
        with self._con.cursor() as cur:
            cur.executemany(translate(sql), [tuple(p) for p in seq])

    def executescript(self, script):
        self._con.execute(script)

    def commit(self):
        self._con.commit()

    def rollback(self):
        self._con.rollback()

    def close(self):
        if self._con is not None:
            if self._con.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                self._con.rollback()
            self._pool.putconn(self._con)
            self._con = None


_POOL: ConnectionPool | None = None


def pool(url: str) -> ConnectionPool:
    global _POOL
    if _POOL is None:
        _POOL = ConnectionPool(url, min_size=1, max_size=5, kwargs={"autocommit": False, "prepare_threshold": None},
                               check=ConnectionPool.check_connection, open=True)
    return _POOL


SCHEMA_PG = """
CREATE TABLE IF NOT EXISTS users(
  id BIGSERIAL PRIMARY KEY, username TEXT UNIQUE NOT NULL, nom TEXT, role TEXT NOT NULL CHECK(role IN ('ADMIN','COMPTABLE','VERIFICATEUR')),
  salt TEXT NOT NULL, pwd_hash TEXT NOT NULL, actif INTEGER DEFAULT 1, must_change INTEGER DEFAULT 0, failed INTEGER DEFAULT 0,
  locked_until TEXT, created TEXT, last_login TEXT, pwd_changed TEXT);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, user_id BIGINT REFERENCES users(id), created TEXT, last_seen TEXT, ip TEXT, ua TEXT);
CREATE TABLE IF NOT EXISTS login_attempts(ip TEXT, ts TEXT, ok INTEGER);
CREATE TABLE IF NOT EXISTS entities(id BIGSERIAL PRIMARY KEY, code TEXT UNIQUE NOT NULL, nom TEXT, ca_ht TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS imports(
  id BIGSERIAL PRIMARY KEY, entity_id BIGINT REFERENCES entities(id), kind TEXT CHECK(kind IN ('gl','bank')),
  filename TEXT, sha256 TEXT, size BIGINT, stored_path TEXT, imported_at TEXT, user_id BIGINT,
  report_json TEXT, bank_account TEXT, actif INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS entries(
  import_id BIGINT REFERENCES imports(id), line_no INTEGER, account TEXT, date TEXT, journal TEXT, piece TEXT,
  libelle TEXT, lettrage TEXT, debit TEXT, credit TEXT, date_piece TEXT, date_echeance TEXT, account_label TEXT);
CREATE INDEX IF NOT EXISTS ix_entries_imp ON entries(import_id);
CREATE TABLE IF NOT EXISTS bank_lines(
  import_id BIGINT REFERENCES imports(id), line_no INTEGER, date_operation TEXT, date_valeur TEXT, libelle TEXT,
  debit TEXT, credit TEXT, solde TEXT, reference TEXT);
CREATE INDEX IF NOT EXISTS ix_bank_imp ON bank_lines(import_id);
CREATE TABLE IF NOT EXISTS dossiers(
  id BIGSERIAL PRIMARY KEY, entity_id BIGINT REFERENCES entities(id), label TEXT, start TEXT, "end" TEXT, created TEXT,
  last_run TEXT, result_json TEXT, rules_version TEXT, UNIQUE(entity_id, label));
CREATE TABLE IF NOT EXISTS anomalies(
  id BIGSERIAL PRIMARY KEY, dossier_id BIGINT REFERENCES dossiers(id), fingerprint TEXT, code TEXT, categorie TEXT,
  criticite TEXT, message TEXT, details_json TEXT, statut TEXT DEFAULT 'Ouvert', justification TEXT, auto INTEGER DEFAULT 0,
  commentaire_verif TEXT, first_seen TEXT, last_seen TEXT, present INTEGER DEFAULT 1, UNIQUE(dossier_id, fingerprint));
CREATE TABLE IF NOT EXISTS drafts(
  id BIGSERIAL PRIMARY KEY, dossier_id BIGINT REFERENCES dossiers(id), fingerprint TEXT, payload_json TEXT,
  statut TEXT DEFAULT 'Proposé', commentaire TEXT, present INTEGER DEFAULT 1, UNIQUE(dossier_id, fingerprint));
CREATE TABLE IF NOT EXISTS estimations(
  id BIGSERIAL PRIMARY KEY, entity_id BIGINT REFERENCES entities(id), type TEXT, libelle TEXT, compte TEXT, montant TEXT,
  date TEXT, expiration TEXT, statut TEXT DEFAULT 'Active', created_by TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS rules(
  id BIGSERIAL PRIMARY KEY, entity_id BIGINT, type TEXT CHECK(type IN ('justification','brouillard')), code TEXT,
  motif TEXT NOT NULL, justification TEXT, compte TEXT, libelle TEXT, confiance DOUBLE PRECISION DEFAULT 0.9, actif INTEGER DEFAULT 1,
  created_by TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS checklist(
  dossier_id BIGINT REFERENCES dossiers(id), step INTEGER, label TEXT, statut TEXT DEFAULT 'À faire',
  commentaire TEXT, updated_by TEXT, updated_at TEXT, PRIMARY KEY(dossier_id, step));
CREATE TABLE IF NOT EXISTS relances(
  id BIGSERIAL PRIMARY KEY, entity_id BIGINT REFERENCES entities(id), side TEXT, compte TEXT, ligne INTEGER, date TEXT,
  canal TEXT, note TEXT, username TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS tva_declarations(entity_id BIGINT REFERENCES entities(id), mois TEXT, tva_due TEXT, credit TEXT,
  saisi_par TEXT, saisi_le TEXT, PRIMARY KEY(entity_id, mois));
CREATE TABLE IF NOT EXISTS mapping_profiles(signature TEXT PRIMARY KEY, kind TEXT, mapping_json TEXT, created TEXT);
CREATE TABLE IF NOT EXISTS raw_files(sha256 TEXT PRIMARY KEY, filename TEXT, data BYTEA NOT NULL, created TEXT);
CREATE TABLE IF NOT EXISTS tva_sources(
  id BIGSERIAL PRIMARY KEY, entity_id BIGINT REFERENCES entities(id), source TEXT, periode TEXT,
  complement INTEGER DEFAULT 0, filename TEXT, sha256 TEXT, stored_path TEXT, rang INTEGER, imported_at TEXT,
  user_id BIGINT, resume_json TEXT, lignes_json TEXT, actif INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS audit_log(
  id BIGSERIAL PRIMARY KEY, ts TEXT NOT NULL, username TEXT, role TEXT, action TEXT NOT NULL,
  object_type TEXT, object_id TEXT, entity_id BIGINT, before_json TEXT, after_json TEXT, prev_hash TEXT, hash TEXT);
CREATE OR REPLACE FUNCTION audit_immuable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'audit_log est immuable'; END $$;
DROP TRIGGER IF EXISTS audit_no_update ON audit_log;
CREATE TRIGGER audit_no_update BEFORE UPDATE OR DELETE ON audit_log FOR EACH ROW EXECUTE FUNCTION audit_immuable();
DROP TRIGGER IF EXISTS audit_no_truncate ON audit_log;
CREATE TRIGGER audit_no_truncate BEFORE TRUNCATE ON audit_log FOR EACH STATEMENT EXECUTE FUNCTION audit_immuable();
"""
