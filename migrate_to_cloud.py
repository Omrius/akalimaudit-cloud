"""Copie intégrale de la base locale (SQLite) vers la base cloud (PostgreSQL / Neon).

Usage : python migrate_to_cloud.py <chemin plateforme.sqlite> <DATABASE_URL>
La base cible doit être vide. Copie comptes, sessions exclues, sociétés, imports (fichiers bruts compris), écritures,
dossiers, anomalies et justifications, brouillard, estimations, règles, checklist, relances, paramètres, déclarations
TVA et le journal d'audit à l'identique (la chaîne d'empreintes reste vérifiable)."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import psycopg

ORDER = ["users", "entities", "imports", "entries", "bank_lines", "dossiers", "anomalies", "drafts", "estimations", "rules",
         "checklist", "relances", "settings", "tva_declarations", "mapping_profiles", "audit_log"]
SERIAL = ["users", "entities", "imports", "dossiers", "anomalies", "drafts", "estimations", "rules", "relances", "audit_log"]


def main(src: str, url: str) -> None:
    root = Path(__file__).resolve().parent
    sys.path.insert(0, str(root))
    from app.storage.pg import SCHEMA_PG
    s = sqlite3.connect(src)
    s.row_factory = sqlite3.Row
    with psycopg.connect(url) as d:
        d.execute(SCHEMA_PG)
        if d.execute("SELECT count(*) FROM users").fetchone()[0] or d.execute("SELECT count(*) FROM audit_log").fetchone()[0]:
            sys.exit("La base cible n'est pas vide : migration annulée.")
        for t in ORDER:
            rows = s.execute(f"SELECT * FROM {t}").fetchall()
            if not rows:
                print(f"{t:18} 0")
                continue
            cols = rows[0].keys()
            vals = [tuple(r) for r in rows]
            if t == "imports":  # fichiers bruts : du disque vers la table raw_files
                i_sp, i_sha, i_fn = cols.index("stored_path"), cols.index("sha256"), cols.index("filename")
                out = []
                for v in vals:
                    p = Path(v[i_sp] or "")
                    if not p.is_absolute():
                        p = Path(src).parent / "raw" / p.name
                    if not p.exists():
                        p = Path(src).parent / "raw" / Path(v[i_sp] or "").name
                    if p.exists():
                        d.execute("INSERT INTO raw_files VALUES(%s,%s,%s,now()::text) ON CONFLICT DO NOTHING", (v[i_sha], v[i_fn], p.read_bytes()))
                    v = list(v)
                    v[i_sp] = f"db:{v[i_sha]}"
                    out.append(tuple(v))
                vals = out
            qcols = ", ".join(f'"{c}"' for c in cols)
            with d.cursor() as c:
                c.executemany(f"INSERT INTO {t}({qcols}) VALUES({', '.join(['%s'] * len(cols))})", vals)
            print(f"{t:18} {len(vals)}")
        for t in SERIAL:
            d.execute(f"SELECT setval(pg_get_serial_sequence('{t}','id'), COALESCE((SELECT max(id) FROM {t}), 0) + 1, false)")
        rules = (root / "config" / "rules_maroc.json").read_text(encoding="utf-8")
        d.execute("INSERT INTO settings VALUES('rules_json', %s) ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value", (json.dumps(json.loads(rules), ensure_ascii=False),))
        sync_cfg = Path(src).parent / "sync_cloud.json"
        if sync_cfg.exists():  # jeton du poste : seule son empreinte est stockée en base
            import hashlib
            tok = json.loads(sync_cfg.read_text(encoding="utf-8-sig"))["token"]
            d.execute("INSERT INTO settings VALUES('sync_token_sha256', %s) ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value",
                      (hashlib.sha256(tok.encode()).hexdigest(),))
        d.commit()
    print("Migration terminée.")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
