"""Chargement de la configuration réglementaire externalisée."""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "rules_maroc.json"


_CACHE: dict = {}


def _cloud() -> bool:
    return "postgres" in os.environ.get("DATABASE_URL", "")


def load_rules(path: Path | None = None) -> dict:
    """Paramètres réglementaires : fichier versionné, ou — en hébergement cloud — version modifiée conservée en base."""
    if path is None and _cloud():
        if _CACHE and time.time() - _CACHE["t"] < 30:
            return json.loads(_CACHE["v"])
        from app.storage.db import tx
        with tx() as con:
            r = con.execute("SELECT value FROM settings WHERE key='rules_json'").fetchone()
        if r:
            _CACHE.update(t=time.time(), v=r["value"])
            return json.loads(r["value"])
    with open(path or CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def rules_hash(rules: dict) -> str:
    return hashlib.sha256(json.dumps(rules, sort_keys=True).encode()).hexdigest()[:12]


def save_rules(rules: dict, path: Path | None = None) -> None:
    if path is None and _cloud():
        from app.storage.db import tx
        v = json.dumps(rules, ensure_ascii=False)
        with tx() as con:
            con.execute("INSERT OR REPLACE INTO settings VALUES('rules_json', ?)", (v,))
        _CACHE.update(t=time.time(), v=v)
        return
    p = path or CONFIG_PATH
    tmp = p.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(rules, f, ensure_ascii=False, indent=2)
    tmp.replace(p)


def starts(account: str, prefixes) -> bool:
    return any(account.startswith(p) for p in prefixes)
