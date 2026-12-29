"""AkalimAudit — envoi automatique des Grands Livres et relevés du dossier « comtpa » vers la plateforme en ligne.

Utilise la même sélection de fichiers que l'import local (un GL par société, .xlsx préféré ; relevés « Relevé <SOCIÉTÉ> … »),
n'envoie que les fichiers dont l'empreinte SHA-256 est inconnue du serveur. Paramètres : data/sync_cloud.json
  {"url": "https://audit.itbabar.com", "token": "<jeton de synchronisation>", "intervalle_secondes": 120}
Usage : python sync_cloud.py [--une-fois]
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from app.core.config import load_rules  # noqa: E402
from app.services import select_files  # noqa: E402

CFG = ROOT / "data" / "sync_cloud.json"
LOG = ROOT / "data" / "sync_cloud.log"


FAILED = ROOT / "data" / "sync_refuses.json"  # fichiers refusés par le serveur : on ne les renvoie pas tant qu'ils ne changent pas
MAX_BYTES = 25 * 1024 * 1024


def log(msg: str) -> None:
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    if sys.stdout is not None:  # pythonw (démarrage automatique) n'a pas de console
        print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def run_once(cfg: dict) -> dict:
    h = {"X-Sync-Token": cfg["token"]}
    with httpx.Client(base_url=cfg["url"].rstrip("/"), timeout=600, headers=h) as c:
        r = c.get("/api/sync/known")
        r.raise_for_status()
        known = set(r.json()["sha256"])
        rules = load_rules()
        files = select_files(rules)
        res = {"fichiers_vus": len(files), "importes": [], "ignores": 0, "erreurs": []}
        failed = json.loads(FAILED.read_text(encoding="utf-8")) if FAILED.exists() else {}
        for kind, code, f in files:
            if f.stat().st_size > MAX_BYTES:
                res["ignores"] += 1
                continue
            data = f.read_bytes()
            sha = hashlib.sha256(data).hexdigest()
            if sha in known or sha in failed:
                res["ignores"] += 1
                continue
            log(f"Envoi {f.name} ({len(data) // 1024} Ko)")
            r = c.post("/api/sync/upload", data={"kind": kind, **({"code": code} if code else {})},
                       files={"file": (f.name, data)})
            if r.status_code == 200:
                out = r.json()
                if not out.get("doublon"):
                    res["importes"].append(out)
                    log(f"  importé : {out.get('type')} {out.get('entite')} ({out.get('lignes')} lignes)")
                else:  # déjà en ligne sous une autre forme : inutile de le renvoyer à chaque cycle
                    failed[sha] = {"fichier": str(f), "erreur": "déjà en ligne", "doublon": True}
                    FAILED.write_text(json.dumps(failed, ensure_ascii=False, indent=1), encoding="utf-8")
            else:
                msg = r.json().get("detail", r.text) if r.headers.get("content-type", "").startswith("application/json") else r.text[:200]
                res["erreurs"].append({"fichier": f.name, "erreur": msg})
                log(f"  erreur : {msg}")
                if r.status_code in (400, 413, 422):
                    failed[sha] = {"fichier": str(f), "erreur": msg}
                    FAILED.write_text(json.dumps(failed, ensure_ascii=False, indent=1), encoding="utf-8")
        if res["importes"] or res["erreurs"]:
            c.post("/api/sync/done", json=res)
        return res


def main() -> None:
    if not CFG.exists():
        print(f"Paramètres absents : {CFG}")
        sys.exit(1)
    cfg = json.loads(CFG.read_text(encoding="utf-8-sig"))
    once = "--une-fois" in sys.argv
    while True:
        try:
            res = run_once(cfg)
            if res["importes"] or res["erreurs"] or once:
                log(f"Synchronisation : {len(res['importes'])} importé(s), {res['ignores']} déjà en ligne, {len(res['erreurs'])} erreur(s)")
        except Exception as e:  # noqa — réseau coupé, serveur en veille : on réessaie au tour suivant
            log(f"Synchronisation impossible pour l'instant : {e}")
        if once:
            return
        time.sleep(max(60, int(cfg.get("intervalle_secondes", 120))))


if __name__ == "__main__":
    main()
