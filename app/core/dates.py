"""Parsing et arithmétique de dates déterministe."""
from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta


def _century(yy: int) -> int:
    return 2000 + yy if yy < 70 else 1900 + yy


def parse_date(raw) -> date | None:
    """Parse JJ/MM/AA, JJ/MM/AAAA, ISO, JJMMAA (Sage, zéro initial supprimé : 10126 = 01/01/26),
    datetime Excel."""
    if raw is None or raw == "":
        return None
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    if isinstance(raw, float) and raw.is_integer():
        raw = int(raw)
    if isinstance(raw, int):
        s = str(raw)
        if 5 <= len(s) <= 6:  # format Sage JJMMAA numérique
            s = s.zfill(6)
            return _safe(_century(int(s[4:6])), int(s[2:4]), int(s[0:2]))
        if len(s) == 8:  # JJMMAAAA ou AAAAMMJJ
            if s.startswith(("19", "20")):
                return _safe(int(s[0:4]), int(s[4:6]), int(s[6:8]))
            return _safe(int(s[4:8]), int(s[2:4]), int(s[0:2]))
        if 20000 < raw < 80000:  # numéro de série Excel
            return date(1899, 12, 30) + timedelta(days=raw)
        return None
    s = str(raw).strip()
    if not s:
        return None
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T].*)?", s)
    if m:
        return _safe(int(m[1]), int(m[2]), int(m[3]))
    m = re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})", s)
    if m:
        y = int(m[3])
        return _safe(_century(y) if y < 100 else y, int(m[2]), int(m[1]))
    if s.isdigit():
        return parse_date(int(s))
    return None


def _safe(y, m, d):
    try:
        return date(int(y), int(m), int(d))
    except (ValueError, TypeError):
        return None


def end_of_month(d: date) -> date:
    return date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])


def add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    y = d.year + m // 12
    m = m % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def months_started(start: date, end: date) -> int:
    """Nombre de mois (ou fractions de mois entamées) entre start (exclu) et end.

    Ex. échéance 15/03, paiement 16/03 -> 1 ; 15/04 -> 1 ; 16/04 -> 2. 0 si end <= start.
    """
    if end <= start:
        return 0
    n = 0
    cursor = start
    while cursor < end:
        n += 1
        cursor = add_months(start, n)
    return n


def month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"
