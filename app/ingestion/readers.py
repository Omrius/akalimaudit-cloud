"""Lecture brute de fichiers tabulaires (txt/csv/xlsx/xls/pdf) -> liste de lignes de cellules."""
from __future__ import annotations

import csv
import re
import io
from pathlib import Path

ACCENTS = "éèàçêôûùâîë°ÉÈÀÇ"


def fix_mojibake(s: str) -> str:
    """Répare les libellés doublement encodés (UTF-8 relu en ANSI), ex. 'DÃ©cembre', et 'Nø' (° DOS relu en ANSI)."""
    if "ø" in s:
        s = re.sub(r"(?<=[Nn])ø", "°", s)
    if "Ã" not in s and "â€" not in s and "Â" not in s:
        return s

    def fix(m):
        frag = m.group(0)
        for enc in ("cp1252", "latin-1"):
            try:
                return frag.encode(enc).decode("utf-8")
            except (UnicodeEncodeError, UnicodeDecodeError):
                continue
        return frag
    # corrige fragment par fragment (une ligne peut mêler texte sain et texte doublement encodé)
    return re.sub(r"(?:[ÃÂ][\u0080-ÿŒœŠšŸŽžƒˆ˜–-›€™]|â€[\u0080-ÿ‘-›€™])+", fix, s)


def decode_bytes(data: bytes) -> tuple[str, str]:
    """Détecte l'encodage : UTF-8, sinon le meilleur entre cp850 (DOS/Sage) et cp1252."""
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8"), "utf-8-sig"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    best = None
    for enc in ("cp850", "cp1252"):
        txt = data.decode(enc, errors="replace")
        score = sum(txt.count(c) for c in ACCENTS) - 3 * txt.count("�")
        # caractères de dessin de boîte = signe d'un mauvais choix pour cp850
        score -= 2 * sum(txt.count(c) for c in "│┤╡╢╖╕╣║╗╝╜╛┐└┴┬├─┼")
        if best is None or score > best[0]:
            best = (score, enc, txt)
    return best[2], best[1]


def sniff_delimiter(sample: str) -> str:
    lines = [l for l in sample.splitlines()[:50] if l.strip()]
    best, best_score = "\t", -1
    for d in ("\t", ";", "|", ","):
        counts = [l.count(d) for l in lines]
        if not counts:
            continue
        mode = max(set(counts), key=counts.count)
        score = mode * counts.count(mode) if mode else 0
        if score > best_score:
            best, best_score = d, score
    return best


def read_rows(path: str | Path, data: bytes | None = None) -> tuple[list[list], str, str | None]:
    """Retourne (rows, format, encodage)."""
    p = Path(path)
    ext = p.suffix.lower()
    if data is None:
        data = p.read_bytes()
    if ext in (".xlsx", ".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        wb.close()
        return [[fix_mojibake(c) if isinstance(c, str) else c for c in r] for r in rows], "xlsx", None
    if ext == ".xls":
        try:
            import xlrd  # optionnel
        except ImportError as e:
            raise ValueError("Format .xls : installer 'xlrd' ou réenregistrer en .xlsx") from e
        book = xlrd.open_workbook(file_contents=data)
        sh = book.sheet_by_index(0)
        return [sh.row_values(i) for i in range(sh.nrows)], "xls", None
    if ext == ".pdf":
        import pdfplumber
        rows: list[list] = []
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for page in pdf.pages:
                for table in page.extract_tables() or []:
                    rows.extend([list(r) for r in table])
        return rows, "pdf", None
    text, enc = decode_bytes(data)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x85", "")
    delim = sniff_delimiter(text[:20000])
    reader = csv.reader(io.StringIO(text), delimiter=delim, quotechar='"')
    rows = [[fix_mojibake(c) for c in r] for r in reader]
    return rows, ("txt" if ext == ".txt" else "csv"), enc
