"""Arithmétique monétaire déterministe (Decimal, arrondi bancaire comptable HALF_UP)."""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

ZERO = Decimal("0.00")
CENT = Decimal("0.01")


def q(x) -> Decimal:
    """Quantize à 2 décimales."""
    if x is None:
        return ZERO
    if not isinstance(x, Decimal):
        x = Decimal(str(x))
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


_SPACES = re.compile(r"[\s  ']")


def parse_amount(raw) -> Decimal | None:
    """Parse un montant au format marocain/français ou anglais.

    Gère : espaces/points milliers, virgule ou point décimal, parenthèses négatives,
    signe moins en fin (`1.234,50-`), symboles DH/MAD. Retourne None si vide.
    """
    if raw is None:
        return None
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float, Decimal)):
        return q(Decimal(str(raw)))
    s = str(raw).strip()
    if not s:
        return None
    s = re.sub(r"(?i)\b(MAD|DH|DHS)\b", "", s).strip()
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg, s = True, s[1:-1]
    if s.endswith("-"):
        neg, s = True, s[:-1]
    if s.startswith("-"):
        neg, s = (not neg), s[1:]
    if s.startswith("+"):
        s = s[1:]
    s = _SPACES.sub("", s)
    if not s:
        return None
    if "," in s and "." in s:
        # le séparateur le plus à droite est le décimal
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".") if s.count(",") == 1 else s.replace(",", "")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    elif s.count(".") == 1:
        # "1.234" ambigu : 3 chiffres après le point et entier court => milliers
        ent, dec = s.split(".")
        if len(dec) == 3 and ent.lstrip("-").isdigit() and len(ent) <= 3 and ent != "0":
            s = ent + dec
    try:
        v = Decimal(s)
    except InvalidOperation:
        return None
    return q(-v if neg else v)


def fmt(d: Decimal | None) -> str:
    if d is None:
        return ""
    s = f"{q(d):,.2f}"
    return s.replace(",", " ").replace(".", ",")
