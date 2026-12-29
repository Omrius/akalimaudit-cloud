"""Sécurité : hachage des mots de passe, politique de robustesse, génération, jetons de session."""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import string

ITERATIONS = 600_000          # PBKDF2-HMAC-SHA256 (recommandation OWASP 2023+)
LEGACY_ITERATIONS = 200_000
SESSION_IDLE_MIN = 240        # déconnexion après 4 h d'inactivité
SESSION_MAX_H = 12            # durée de vie maximale d'une session
MAX_FAILED = 5                # échecs avant verrouillage du compte
LOCK_MIN = 15                 # durée du verrouillage
IP_WINDOW_MIN = 15
IP_MAX_ATTEMPTS = 30          # tentatives par adresse IP et par fenêtre

COMMON = {"password", "motdepasse", "azerty", "qwerty", "123456", "admin", "comptable", "verificateur", "akalim", "akalimaudit", "maroc"}


def hash_password(pwd: str, salt: str | None = None, iterations: int = ITERATIONS) -> tuple[str, str]:
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", pwd.encode(), salt.encode(), iterations).hex()
    return salt, f"pbkdf2_sha256${iterations}${dk}"


def verify_password(pwd: str, salt: str, stored: str) -> bool:
    if stored.startswith("pbkdf2_sha256$"):
        _, it, dk = stored.split("$", 2)
        cand = hashlib.pbkdf2_hmac("sha256", pwd.encode(), salt.encode(), int(it)).hex()
        return hmac.compare_digest(cand, dk)
    cand = hashlib.pbkdf2_hmac("sha256", pwd.encode(), salt.encode(), LEGACY_ITERATIONS).hex()
    return hmac.compare_digest(cand, stored)


def needs_rehash(stored: str) -> bool:
    return not stored.startswith(f"pbkdf2_sha256${ITERATIONS}$")


def policy_errors(pwd: str, username: str = "") -> list[str]:
    e = []
    if len(pwd) < 12:
        e.append("au moins 12 caractères")
    if not re.search(r"[a-z]", pwd):
        e.append("une minuscule")
    if not re.search(r"[A-Z]", pwd):
        e.append("une majuscule")
    if not re.search(r"\d", pwd):
        e.append("un chiffre")
    if not re.search(r"[^A-Za-z0-9]", pwd):
        e.append("un caractère spécial")
    low = pwd.lower()
    if username and username.lower() in low:
        e.append("ne pas contenir l'identifiant")
    if any(w in low for w in COMMON):
        e.append("ne pas contenir de mot courant (admin, azerty, akalim…)")
    if re.search(r"(.)\1\1\1", pwd):
        e.append("pas 4 caractères identiques à la suite")
    return e


def generate_password(length: int = 20) -> str:
    """Mot de passe aléatoire cryptographique, sans caractères ambigus (0/O, 1/l/I)."""
    lower = "abcdefghijkmnpqrstuvwxyz"
    upper = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    digits = "23456789"
    special = "!#$%&*+-=?@^_~"
    pool = lower + upper + digits + special
    while True:
        pwd = [secrets.choice(lower), secrets.choice(upper), secrets.choice(digits), secrets.choice(special)]
        pwd += [secrets.choice(pool) for _ in range(length - 4)]
        secrets.SystemRandom().shuffle(pwd)
        p = "".join(pwd)
        if not policy_errors(p):
            return p


def new_token() -> tuple[str, str]:
    """Jeton remis au navigateur, et son empreinte stockée en base (le jeton lui-même n'est jamais stocké)."""
    tok = secrets.token_urlsafe(32)
    return tok, token_hash(tok)


def token_hash(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


_ = string  # (import conservé pour lisibilité)
