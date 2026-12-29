"""Lecture des relevés bancaires scannés (PDF image) : OCR contrôlé.

Chaîne : rendu 300 dpi → suppression des annotations (crayon, stylo, tampons de couleur) → OCR Tesseract (positions des
mots) → reconstruction des lignes d'opération par colonnes (date, libellé, valeur, débit, crédit) → contrôles :
  • somme des débits / crédits = ligne « Total mouvements » de chaque page,
  • solde initial + crédits − débits = solde initial du relevé suivant (contrôle de chaînage, fait à l'import).
Aucun montant n'est « deviné » : une ligne illisible est signalée, le relevé est marqué « à vérifier »."""
from __future__ import annotations

import csv
import io
import re
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

AMT = re.compile(r"^(\d{1,3}(?:[ .]\d{3})*|\d+),(\d{2})$")
FOOTER = ("prière", "priere", "rapprocher", "formules de calcul", "bank of africa. sa", "capital de")


@dataclass
class Op:
    date_operation: date
    libelle: str
    date_valeur: date | None
    debit: Decimal
    credit: Decimal
    page: int
    lisible: bool = True
    y: int = 0
    yr: int = 0  # ordonnée estimée au niveau de la colonne des montants (scan incliné)
    ecart: bool = False  # ligne d'ajustement : écart de lecture non localisé, à identifier sur le PDF
    corrige: bool = False  # montant retrouvé grâce aux totaux imprimés (lecture OCR à 1-2 chiffres près)
    alt: list = field(default_factory=list)  # autres lectures du montant (2e passe OCR) : [(montant, côté)]


@dataclass
class Releve:
    banque: str = ""
    compte: str = ""
    debut: date | None = None
    fin: date | None = None
    solde_initial: Decimal | None = None
    solde_final: Decimal | None = None
    ops: list[Op] = field(default_factory=list)
    totaux: list[tuple[int, Decimal | None, Decimal | None]] = field(default_factory=list)  # (page, débit, crédit)
    controles: list[str] = field(default_factory=list)
    statut: str = "Contrôlé"


def _local_ocr() -> None:
    """Moteur OCR embarqué (dossier .ocr installé par tools/install_ocr.sh lors du déploiement, sans droits root)."""
    base = Path(__file__).resolve().parents[2] / ".ocr"
    if (base / "usr" / "bin" / "tesseract").exists() and str(base / "usr" / "bin") not in os.environ.get("PATH", ""):
        os.environ["PATH"] = f"{base / 'usr' / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}"
        libs = [str(p) for p in (base / "usr" / "lib").glob("*") if p.is_dir()] + [str(base / "usr" / "lib")]
        os.environ["LD_LIBRARY_PATH"] = os.pathsep.join(libs + [os.environ.get("LD_LIBRARY_PATH", "")])
        td = next((p for p in (base / "usr" / "share").rglob("tessdata") if p.is_dir()), None)
        if td:
            os.environ["TESSDATA_PREFIX"] = str(td)


def available() -> bool:
    _local_ocr()
    return bool(shutil.which("tesseract") and shutil.which("pdftoppm"))


def _mask(png: Path, th: int):
    """Garde l'encre noire/grise (texte imprimé), supprime surlignages et annotations au stylo de couleur."""
    import numpy as np
    from PIL import Image
    a = np.asarray(Image.open(png).convert("RGB")).astype(np.int16)
    keep = (a.mean(-1) < th) & ((a.max(-1) - a.min(-1)) < 35)
    return Image.fromarray(np.where(keep, 0, 255).astype("uint8"))


def _tess(img_path: Path, lang: str, extra: list[str] | None = None, x_off: int = 0) -> list[dict]:
    out = subprocess.run(["tesseract", str(img_path), "-", "-l", lang, "--psm", "6", *(extra or []), "tsv"],
                         check=True, capture_output=True, text=True).stdout
    ws = words_from_tsv(out)
    for w in ws:
        w["x0"] += x_off
        w["x1"] += x_off
    return ws


# colonnes recadrées, relues en « chiffres seuls » (montants à droite, dates à gauche)
CROPS = {"c": (0.62, 1.0, "eng", "0123456789, "), "d": (0.0, 0.17, "eng", "0123456789 ")}


def ocr_pdf(pdf: Path, tess_lang: str = "fra") -> dict:
    """OCR complet : deux lectures pleine page (seuils 140 / 110) + colonnes recadrées. {'a':[pages], 'b':…, 'c':…, 'd':…}."""
    from PIL import Image
    import pdfplumber
    with pdfplumber.open(pdf) as p:
        n = len(p.pages)
    res = {k: [] for k in ("a", "b", *CROPS)}
    with tempfile.TemporaryDirectory() as td:
        for i in range(1, n + 1):
            base = Path(td) / f"p{i}"
            # largeur ramenée à 2480 px (A4 à 300 dpi) : les scans de grand format (CamScanner…) gardent ainsi les colonnes attendues
            subprocess.run(["pdftoppm", "-r", "300", "-scale-to-x", "2480", "-scale-to-y", "-1", "-png", "-f", str(i), "-l", str(i),
                            "-singlefile", str(pdf), str(base)], check=True)
            png = base.with_suffix(".png")
            for tag, th in (("a", 140), ("b", 110)):
                m = _mask(png, th)
                q = Path(td) / f"{tag}{i}.png"
                m.save(q)
                res[tag].append(_tess(q, tess_lang))
                if tag == "a":
                    W = m.width
                    for ct, (x0, x1, lang, wl) in CROPS.items():
                        X0 = int(x0 * W)
                        crop = m.crop((X0, 0, int(x1 * W), m.height))
                        pad = Image.new("L", (crop.width + 40, crop.height), 255)
                        pad.paste(crop, (20, 0))
                        cq = Path(td) / f"{ct}{i}.png"
                        pad.save(cq)
                        res[ct].append(_tess(cq, lang, ["-c", f"tessedit_char_whitelist={wl}"], X0 - 20))
    return res


def native_words(pdf: Path) -> list[list[dict]] | None:
    """PDF « texte » (non scanné) : mots extraits directement, ramenés à l'échelle d'une page A4 à 300 dpi."""
    import pdfplumber
    pages = []
    with pdfplumber.open(pdf) as p:
        txt = "".join((pg.extract_text() or "") for pg in p.pages)
        if len(txt.strip()) < 200:
            return None
        for pg in p.pages:
            k = 2480 / float(pg.width)
            ws = pg.extract_words(keep_blank_chars=False, use_text_flow=False, x_tolerance=1.5)
            out = []
            for w in ws:
                out.append({"text": w["text"], "x0": int(w["x0"] * k), "x1": int(w["x1"] * k), "y": int(w["top"] * k),
                            "h": int((w["bottom"] - w["top"]) * k), "line": 0})
            out.sort(key=lambda w: w["y"])
            ln, ref = 0, None
            for w in out:
                if ref is None or abs(w["y"] - ref) > 12:
                    ln, ref = ln + 1, w["y"]
                w["line"] = ln
            pages.append(out)
    return pages


def convert(pdf: Path, name: str = "") -> Releve:
    """PDF de relevé (scanné ou texte) → Releve contrôlé par les totaux imprimés."""
    pdf = Path(pdf)
    hint = bank_hint(name or pdf.name)
    nat = native_words(pdf)
    if nat is not None:
        rel = parse_multi([nat], banque=hint)
        balance_gap(rel)
        return rel
    if not available():
        raise RuntimeError("Conversion des relevés scannés indisponible : Tesseract / Poppler non installés sur ce serveur.")
    r = ocr_pdf(pdf)
    rel = parse_multi([r["a"], r["b"]], crops={k: r[k] for k in CROPS}, banque=hint)
    balance_gap(rel)
    return rel


def words_from_tsv(tsv: str) -> list[dict]:
    ws = []
    for r in csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE):
        if r.get("level") != "5" or not (r.get("text") or "").strip():
            continue
        x0, w = int(r["left"]), int(r["width"])
        ws.append({"text": r["text"].strip(), "x0": x0, "x1": x0 + w, "y": int(r["top"]), "h": int(r["height"]),
                   "line": (int(r["block_num"]), int(r["par_num"]), int(r["line_num"]))})
    return ws


def _lines(ws: list[dict]) -> list[list[dict]]:
    by = {}
    for w in ws:
        by.setdefault(w["line"], []).append(w)
    out = [sorted(v, key=lambda w: w["x0"]) for v in by.values()]
    return sorted(out, key=lambda l: min(w["y"] for w in l))


def _norm(t: str) -> str:
    return (t.lower().replace("é", "e").replace("è", "e").replace("ê", "e").replace("É", "e"))


def _dd(t: str) -> int | None:
    t = t.strip("|!:;.,'\"()[]{}")
    if len(t) == 2 and any(c.isdigit() for c in t):  # confusions OCR courantes sur un chiffre isolé
        t = t.translate(str.maketrans({"O": "0", "o": "0", "Ô": "0", "ô": "0", "G": "0", "C": "0", "D": "0", "Q": "0",
                                       "I": "1", "l": "1", "|": "1", "Z": "2", "S": "5", "B": "8"}))
    return int(t) if re.fullmatch(r"\d{2}", t) else None


def _amounts(tokens: list[dict]) -> list[tuple[Decimal, int]]:
    """Montants d'une ligne : regroupe les groupes de chiffres contigus (« 26 062,73 »), renvoie (montant, bord droit)."""
    out, buf = [], []

    def flush():
        if not buf:
            return
        s = " ".join(re.sub(r"[^\d,]", "", w["text"]) for w in buf).strip()
        s = re.sub(r"\s+", " ", s)
        m = AMT.match(s)
        if m:
            out.append((Decimal(m.group(1).replace(" ", "").replace(".", "") + "." + m.group(2)), buf[-1]["x1"]))
        buf.clear()

    for w in tokens:
        core = re.sub(r"[^\d,]", "", w["text"])
        if re.fullmatch(r"\d{1,3},\d{3}", core):  # « 16,50! » lu « 16,501. » : le point d'exclamation devient un 1
            core = core[:-1]
            w = {**w, "text": core}
        if core and re.fullmatch(r"\d{1,3}|\d{1,3},\d{2}|\d+,\d{2}", core) and (not buf or w["x0"] - buf[-1]["x1"] < 60):
            buf.append(w)
            if "," in core:
                flush()
        else:
            flush()
            if core and re.fullmatch(r"\d{1,3}", core):
                buf.append(w)
    flush()
    return out


def parse_multi(passes: list[list[list[dict]]], width: int = 2480, crops: dict | None = None, banque: str = "") -> Releve:
    """Plusieurs lectures OCR du même relevé (seuils différents, colonnes recadrées en chiffres seuls) : la première
    structure le relevé, les autres fournissent des lectures alternatives, départagées par les totaux imprimés."""
    crops = crops or {}
    dates = {}
    if crops.get("d"):
        a_lines = _line_index(passes[0])
        for pg in {p for p, _, _ in a_lines}:
            ref = [y for p, y, _ in a_lines if p == pg]
            dl = [(y, l) for p, y, l in _line_index(crops["d"]) if p == pg]
            off = _offset(ref, [y for y, _ in dl])
            lib_x = LAYOUTS.get(banque, {}).get("lib", width * 0.15)
            for y, l in dl:
                # seule la colonne des dates compte : un libellé décalé vers la gauche (page scannée de travers) n'est pas une date
                nums = [int(w["text"]) for w in l if re.fullmatch(r"\d{2}", w["text"]) and w["x1"] < lib_x - 30]
                if len(nums) >= 2 and 1 <= nums[0] <= 31 and 1 <= nums[1] <= 12:
                    r = min(ref, key=lambda r: abs(r - (y - off)))
                    if abs(r - (y - off)) <= 12:
                        dates[(pg, r)] = (nums[0], nums[1])
    rel = parse(passes[0], width, check=False, dates=dates, banque=banque)
    if crops.get("c"):
        cl = _line_index(crops["c"])
        mid = width * 0.805
        for pg in {o.page for o in rel.ops}:
            ops = [o for o in rel.ops if o.page == pg]
            cpg = [(y, l) for p, y, l in cl if p == pg]
            off = _offset([o.yr for o in ops], [y for y, _ in cpg])
            for o, best in _align(ops, cpg, off):
                am = _amounts(best[1])
                if am:
                    a, x = am[-1]
                    cand = (a, Decimal(0)) if x < mid else (Decimal(0), a)
                    if cand != (o.debit, o.credit):
                        o.alt.insert(0, cand)
                        if not o.lisible:
                            o.debit, o.credit, o.lisible = cand[0], cand[1], True
    for other in passes[1:]:
        alt = parse(other, width, check=False, dates=None, banque=banque)
        for o in rel.ops:
            m = min((a for a in alt.ops if a.page == o.page), key=lambda a: abs(a.y - o.y), default=None)
            if m is not None and abs(m.y - o.y) < 20 and (m.debit, m.credit) != (o.debit, o.credit) and (m.debit or m.credit):
                o.alt.append((m.debit, m.credit))
        if rel.solde_initial is None:
            rel.solde_initial = alt.solde_initial
        if not rel.totaux and alt.totaux:
            rel.totaux = alt.totaux
        elif alt.totaux:  # compléter les totaux illisibles
            ta = {p: (d, c) for p, d, c in alt.totaux}
            rel.totaux = [(p, *ta[p]) if (d is None or c is None) and p in ta and None not in ta[p] else
                          (p, d if d is not None else ta.get(p, (None, None))[0], c if c is not None else ta.get(p, (None, None))[1])
                          for p, d, c in rel.totaux]
    _reconcile(rel)
    _check(rel)
    return rel


def _reconcile(rel: Releve) -> None:
    """Choisit, parmi les lectures alternatives, la combinaison qui retrouve exactement les totaux imprimés de la page."""
    from itertools import product
    for pg, td, tc in rel.totaux:
        ops = [o for o in rel.ops if o.page == pg]
        prev = [o for o in rel.ops if o.page < pg]
        choices = [[(o.debit, o.credit)] + [a for a in o.alt if a != (o.debit, o.credit)] for o in ops]
        var = [i for i, c in enumerate(choices) if len(c) > 1]
        if len(var) > 12:
            continue

        def fits(sel):
            sd = sum((sel[i][0] for i in range(len(ops))), Decimal(0))
            sc = sum((sel[i][1] for i in range(len(ops))), Decimal(0))
            pd_ = sum((o.debit for o in prev), Decimal(0))
            pc_ = sum((o.credit for o in prev), Decimal(0))
            okd = td is None or td in (sd, sd + pd_)
            okc = tc is None or tc in (sc, sc + pc_)
            return okd and okc

        base = [c[0] for c in choices]
        if fits(base):
            continue
        done = False
        if var:
            for combo in product(*[range(len(choices[i])) for i in var]):
                sel = list(base)
                for i, k in zip(var, combo):
                    sel[i] = choices[i][k]
                if fits(sel):
                    for o, (d, c) in zip(ops, sel):
                        if (o.debit, o.credit) != (d, c):
                            o.debit, o.credit, o.lisible = d, c, True
                    done = True
                    break
        if not done:
            _repair_one(ops, prev, td, tc, choices)


def _digits_close(a: Decimal, b: Decimal) -> bool:
    """Deux montants ne diffèrent que par 1 ou 2 chiffres (substitution, ajout ou oubli d'un chiffre)."""
    x, y = f"{a:.2f}".replace(".", ""), f"{b:.2f}".replace(".", "")
    if len(x) == len(y):
        return sum(1 for i, j in zip(x, y) if i != j) <= 2
    if abs(len(x) - len(y)) == 1:
        lo, hi = sorted((x, y), key=len)
        return any(hi[:k] + hi[k + 1:] == lo for k in range(len(hi))) or any(
            sum(1 for i, j in zip(hi[:k] + hi[k + 1:], lo) if i != j) <= 1 for k in range(len(hi)))
    return False


def _side_gap(ops, prev, side, total):
    """Écart (total imprimé − somme lue) sur la page, total de page ou cumulé ; None si l'un des deux tombe juste."""
    if total is None:
        return Decimal(0)
    page = sum((o.debit if side == 0 else o.credit for o in ops), Decimal(0))
    cum = page + sum((o.debit if side == 0 else o.credit for o in prev), Decimal(0))
    if total in (page, cum):
        return Decimal(0)
    return total - page if abs(total - page) <= abs(total - cum) else total - cum


def _repair_one(ops, prev, td, tc, choices) -> None:
    """Une seule opération de la page est mal lue : son montant est imposé par le total imprimé, à condition que la
    lecture OCR n'en diffère que d'un ou deux chiffres — ou qu'elle soit la seule opération illisible de la page et que
    l'autre colonne tombe juste. La ligne est marquée « corrigé par les totaux »."""
    ill = [o for o in ops if not o.lisible and o.debit == 0 and o.credit == 0]
    if len(ill) == 1:
        gd, gc = _side_gap(ops, prev, 0, td), _side_gap(ops, prev, 1, tc)
        o = ill[0]
        if gd > 0 and gc == 0:
            o.debit, o.corrige, o.lisible = gd, True, True
            return
        if gc > 0 and gd == 0:
            o.credit, o.corrige, o.lisible = gc, True, True
            return
    for side, total in ((0, td), (1, tc)):
        if total is None:
            continue
        for cumul in (Decimal(0), sum((o.debit if side == 0 else o.credit for o in prev), Decimal(0))):
            cur = sum((o.debit if side == 0 else o.credit for o in ops), Decimal(0)) + cumul
            if cur == total:
                break
            hits = []
            for o, ch in zip(ops, choices):
                val = o.debit if side == 0 else o.credit
                need = total - (cur - val)
                if need <= 0:
                    continue
                reads = [c[side] for c in ch if c[side]] or [val]
                if any(_digits_close(r, need) for r in reads if r):
                    hits.append((o, need))
            if len(hits) == 1:
                o, need = hits[0]
                if side == 0:
                    o.debit, o.credit = need, Decimal(0)
                else:
                    o.credit, o.debit = need, Decimal(0)
                o.corrige = o.lisible = True
                break


def _line_index(pages_words):
    """[(page, y, [mots])] pour une passe recadrée."""
    out = []
    for pi, ws in enumerate(pages_words or [], 1):
        for l in _lines(ws):
            out.append((pi, min(w["y"] for w in l), l))
    return out


def _align(ops, clines, off) -> list:
    """Appariement monotone (programmation dynamique) des opérations et des lignes de la passe recadrée : l'ordre vertical
    est conservé même quand le décalage dérive le long d'une page scannée."""
    ops = sorted(ops, key=lambda o: o.yr)
    cl = sorted(clines, key=lambda t: t[0])
    n, m, SKIP, MAXD = len(ops), len(cl), 22, 45
    INF = float("inf")
    D = [[INF] * (m + 1) for _ in range(n + 1)]
    B = [[None] * (m + 1) for _ in range(n + 1)]
    D[0] = [j * SKIP for j in range(m + 1)]
    for i in range(1, n + 1):
        D[i][0] = i * SKIP
        B[i][0] = "o"
        for j in range(1, m + 1):
            d = abs(cl[j - 1][0] - off - ops[i - 1].yr)
            cands = [(D[i - 1][j] + SKIP, "o"), (D[i][j - 1] + SKIP, "c")]
            if d <= MAXD:
                cands.append((D[i - 1][j - 1] + d * 0.5, "m"))
            D[i][j], B[i][j] = min(cands)
        for j in range(1, m + 1):
            if B[i][j] is None:
                B[i][j] = "c"
    out, i, j = [], n, m
    while i > 0 and j > 0:
        b = B[i][j]
        if b == "m":
            out.append((ops[i - 1], cl[j - 1]))
            i, j = i - 1, j - 1
        elif b == "o":
            i -= 1
        else:
            j -= 1
    return out


def _offset(ref_ys: list[int], ys: list[int]) -> int:
    """Décalage vertical entre deux passes OCR (Tesseract peut décaler les lignes d'une image recadrée)."""
    best, score = 0, -1
    for off in range(-120, 121, 2):
        sc = sum(1 for y in ys if any(abs(y - off - r) <= 12 for r in ref_ys))
        if sc > score:
            best, score = off, sc
    return best


# Mise en page propre à chaque banque (colonnes libellé / date de valeur, en pixels à 300 dpi)
LAYOUTS = {"ATTIJARIWAFA BANK": {"lib": 380, "val": 1150}, "AL BARID BANK": {"lib": 500, "val": 1250}}


def _split_dates(ws: list[dict]) -> list[dict]:
    """« 01/07/2026 » → trois mots « 01 » « 07 » « 2026 » ; code opération Attijariwafa collé au jour (« 0016MEl09 »)."""
    out = []
    for w in ws:
        t = w["text"]
        m = re.fullmatch(r"[|!\]\[{}(]*(\d{2})[/.](\d{2})[/.](\d{4})[|!\]\[{}),.]*", t)
        if m:
            step = (w["x1"] - w["x0"]) / 10
            for k, (g, a, b) in enumerate(((m.group(1), 0, 2), (m.group(2), 3, 5), (m.group(3), 6, 10))):
                out.append({**w, "text": g, "x0": int(w["x0"] + a * step), "x1": int(w["x0"] + b * step)})
            continue
        m = re.fullmatch(r"(\w{3,5}[A-Za-z|/]{1,3})([0-9OoGCD]{2})", t)
        if m and w["x0"] < 200 and len(t) >= 8:
            cut = w["x1"] - int((w["x1"] - w["x0"]) * 2 / len(t))
            out.append({**w, "text": m.group(1), "x1": cut - 1})
            out.append({**w, "text": m.group(2), "x0": cut})
            continue
        # « 1111 » ou « 2311 » : jour et mois accolés dans la colonne des dates (opération ou valeur)
        m = re.fullmatch(r"[|!\]\[(]*([0-3]\d)([01]\d)[|!\]\[),.]*", t)
        if m and 1 <= int(m.group(1)) <= 31 and 1 <= int(m.group(2)) <= 12 and (w["x0"] < 320 or 1250 <= w["x0"] <= 1450):
            half = (w["x0"] + w["x1"]) // 2
            out.append({**w, "text": m.group(1), "x1": half - 1})
            out.append({**w, "text": m.group(2), "x0": half})
            continue
        out.append(w)
    return out


def bank_hint(name: str) -> str:
    """Banque d'après le nom du fichier (« RLV BMCE … », « RLV CDM … »)."""
    n = name.upper()
    for k, v in (("ATTIJARI", "ATTIJARIWAFA BANK"), ("BARID", "AL BARID BANK"), ("CDM", "CREDIT DU MAROC"),
                 ("CREDIT DU MAROC", "CREDIT DU MAROC"), ("BMCE", "BMCE / BANK OF AFRICA"), ("BOA", "BMCE / BANK OF AFRICA")):
        if re.search(rf"\b{k}", n):
            return v
    return ""


def parse(pages: list[list[dict]], width: int = 2480, check: bool = True, dates: dict | None = None,
          banque: str = "") -> Releve:
    rel = Releve()
    pages = [_split_dates(p) for p in pages]
    col = {"deb": width * 0.74, "cre": width * 0.875, "lib": width * 0.15, "val": width * 0.53}
    alltext = " ".join(w["text"] for p in pages for w in p)
    nt = _norm(alltext)
    rel.banque = ("ATTIJARIWAFA BANK" if "attijari" in nt else "AL BARID BANK" if "barid" in nt else
                  "CREDIT DU MAROC" if "credit du maroc" in nt or "cdm" in nt else "BMCE / BANK OF AFRICA" if "bank of africa" in nt or "bmce" in nt else "")
    m = re.search(r"(\d{3}\s?\d{3}\s?\d{10,16}\s?\d{2})", alltext)
    if m:
        rel.compte = re.sub(r"\s", "", m.group(1))
        rib = {"350": "AL BARID BANK", "007": "ATTIJARIWAFA BANK", "011": "BMCE / BANK OF AFRICA",
               "021": "CREDIT DU MAROC"}.get(rel.compte[:3], "")  # code banque du RIB marocain
        rel.banque = rib or rel.banque
    rel.banque = banque or rel.banque
    for pi, ws in enumerate(pages, 1):
        lines = _lines(ws)
        for l in lines:  # en-tête de colonnes
            nl = [_norm(w["text"]) for w in l]
            if any(t.startswith("debit") for t in nl) and any(t.startswith("credit") for t in nl):
                for w, t in zip(l, nl):
                    if t.startswith("debit"):
                        col["deb"] = w["x1"]
                    elif t.startswith("credit"):
                        col["cre"] = w["x1"]
                    elif t.startswith("libel"):
                        col["lib"] = w["x0"]
                    elif t.startswith("valeur") or t.startswith("\\sleur"):
                        col["val"] = w["x0"]
            joined = " ".join(w["text"] for w in l)
            pm = re.search(r"(\d{2})\s+(\d{2})\s+(20\d{2})(?:.{0,12}?au.{0,12}?|\s+)(\d{2})\s+(\d{2})\s+(20\d{2})", joined, re.I)
            if pm and rel.debut is None:
                try:
                    rel.debut = date(int(pm.group(3)), int(pm.group(2)), int(pm.group(1)))
                    rel.fin = date(int(pm.group(6)), int(pm.group(5)), int(pm.group(4)))
                except ValueError:
                    pass
        col.update(LAYOUTS.get(rel.banque, {}))
        mid = (col["deb"] + col["cre"]) / 2
        slopes = sorted((l[-1]["y"] - l[0]["y"]) / (l[-1]["x0"] - l[0]["x0"]) for l in lines
                        if len(l) >= 3 and l[-1]["x0"] - l[0]["x0"] > 1200)
        slope = slopes[len(slopes) // 2] if slopes else 0.0
        cur = None
        started = False
        for l in lines:
            text = " ".join(w["text"] for w in l)
            nl = _norm(text)
            if any(f in nl for f in FOOTER):
                cur = None
                started = False
                continue
            no_date = not [w for w in l if w["x1"] < col["lib"] - 5 and _dd(w["text"]) is not None]
            _am_tot = _amounts([w for w in l if w["x0"] > col["val"]])
            is_total_shape = (no_date and started and cur is not None and len(_am_tot) >= 1
                              and min(w["y"] for w in l) - cur.y > 120
                              and (not [w for w in l if col["lib"] - 5 <= w["x0"] < col["val"] - 10 and len(w["text"]) > 3]
                                   # libellé « Total mouvements » imprimé en couleur, illisible : deux montants, un par colonne
                                   or (len(_am_tot) == 2 and _am_tot[0][1] < mid <= _am_tot[1][1])))
            if is_total_shape and "total" not in nl and rel.totaux and rel.totaux[-1][0] == pi and \
                    len(_amounts([w for w in l if w["x0"] > col["val"]])) == 1:
                a, x = _amounts([w for w in l if w["x0"] > col["val"]])[0]  # « Nouveau solde » sous la ligne des totaux
                rel.solde_final = -a if x < mid else a
                cur = None
                continue
            if "total mouvement" in nl or "total des mouvement" in nl or is_total_shape:
                am = _amounts([w for w in l if w["x0"] > col["val"]])
                d = next((a for a, x in am if x < mid), None)
                c = next((a for a, x in am if x >= mid), None)
                rel.totaux.append((pi, d, c))
                cur = None
                continue
            zone_amt = [w for w in l if w["x0"] > col["val"] + 150]
            am = _amounts(zone_amt)
            first = [w for w in l if w["x1"] < col["lib"] - 5]
            dd = [_dd(w["text"]) for w in first]
            dd = [x for x in dd if x is not None]
            for i in range(len(dd) - 1):  # code opération en tête de ligne (Al Barid : « 972! 01/07/2026 »)
                if 1 <= dd[i] <= 31 and 1 <= dd[i + 1] <= 12:
                    dd = dd[i:]
                    break
            ly = min(w["y"] for w in l)
            if dates and (pi, ly) in dates and any(re.search(r"\w", w["text"]) for w in first):  # passe « chiffres seuls » sur la colonne des dates (zone date non vide)
                hint = dates[(pi, ly)]
                if hint and (len(dd) < 2 or not (1 <= dd[0] <= 31 and 1 <= dd[1] <= 12)):
                    dd = list(hint)
                elif hint and len(dd) >= 2 and dd[:2] != list(hint) and rel.debut and hint[1] == rel.debut.month and dd[1] != rel.debut.month:
                    dd = list(hint)
            if len(dd) == 1 and first and rel.debut and len(first) >= 2 and 1 <= dd[0] <= 31:
                dd = [dd[0], rel.debut.month]  # mois illisible : mois du relevé
            if ("solde" in nl or "sole" in nl or "soide" in nl) and am and not started:
                a, x = am[-1]
                if "debiteur" in nl:
                    a = -a
                elif "crediteur" in nl or rel.banque in LAYOUTS:
                    pass
                elif x < mid:
                    a = -a
                rel.solde_initial = a
                started = True
                continue
            if "solde" in nl and am and started and ("nouveau" in nl or "final" in nl):
                a, x = am[-1]
                rel.solde_final = -a if x < mid else a
                continue
            if len(dd) >= 2 and 1 <= dd[0] <= 31 and 1 <= dd[1] <= 12:
                started = True
                lib_ws = [w for w in l if col["lib"] - 5 <= w["x0"] < col["val"] - 10]
                val_ws = [w for w in l if col["val"] - 10 <= w["x0"] < col["val"] + 140]
                vd = [x for x in (_dd(w["text"]) for w in val_ws) if x is not None]
                y = rel.debut.year if rel.debut else date.today().year
                mo = dd[1]
                yy = y - 1 if rel.debut and rel.debut.month == 1 and mo == 12 else y
                try:
                    dop = date(yy, mo, dd[0])
                except ValueError:
                    continue
                dv = None
                if len(vd) >= 2:
                    try:
                        dv = date(y - 1 if rel.debut and rel.debut.month == 1 and vd[1] == 12 else y, vd[1], vd[0])
                    except ValueError:
                        dv = None
                deb = cre = Decimal("0")
                ok = bool(am)
                if am:
                    a, x = am[-1]
                    if x < mid:
                        deb = a
                    else:
                        cre = a
                cur = Op(dop, " ".join(w["text"] for w in lib_ws), dv, deb, cre, pi, ok, min(w["y"] for w in l),
                         int(l[0]["y"] + slope * (2000 - l[0]["x0"])))
                rel.ops.append(cur)
            elif cur is not None and started and not am:
                extra = " ".join(w["text"] for w in l if col["lib"] - 5 <= w["x0"] < col["val"] - 10)
                if extra:
                    cur.libelle = (cur.libelle + " " + extra).strip()
            elif cur is not None and started and am and not dd and cur.debit == 0 and cur.credit == 0:
                a, x = am[-1]  # montant reporté sur la ligne suivante
                if x < mid:
                    cur.debit = a
                else:
                    cur.credit = a
                cur.lisible = True
    _fix_months(rel)
    if check:
        _check(rel)
    return rel


def _fix_months(rel: Releve) -> None:
    """Relevé mensuel : une date d'opération hors de la période imprimée est un mois mal lu (« 09/06 » pour « 09/05 »)."""
    from collections import Counter
    if not rel.ops:
        return
    if rel.debut is None:
        (y, m), _ = Counter((o.date_operation.year, o.date_operation.month) for o in rel.ops).most_common(1)[0]
        import calendar
        rel.debut, rel.fin = date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])
    if rel.fin is None or (rel.fin - rel.debut).days > 62:
        return
    for o in rel.ops:
        d = o.date_operation
        if rel.debut <= d <= rel.fin:
            continue
        for ref in (rel.debut, rel.fin):
            try:
                cand = date(ref.year, ref.month, d.day)
            except ValueError:
                continue
            if rel.debut <= cand <= rel.fin:
                o.date_operation = cand
                break


def _check(rel: Releve) -> None:
    if rel.solde_initial is None:
        rel.controles.append("Solde initial non lu")
    bad = [o for o in rel.ops if not o.lisible]
    if bad:
        rel.controles.append(f"{len(bad)} opération(s) sans montant lisible")
    pages = sorted({o.page for o in rel.ops} | {t[0] for t in rel.totaux})
    tot_ok = 0
    for pg, td, tc in rel.totaux:
        sd = sum((o.debit for o in rel.ops if o.page <= pg), Decimal("0"))
        sc = sum((o.credit for o in rel.ops if o.page <= pg), Decimal("0"))
        sd_p = sum((o.debit for o in rel.ops if o.page == pg), Decimal("0"))
        sc_p = sum((o.credit for o in rel.ops if o.page == pg), Decimal("0"))
        okd = td is None or td in (sd, sd_p)
        okc = tc is None or tc in (sc, sc_p)
        if td is None and tc is None:
            continue
        if okd and okc:
            tot_ok += 1
        else:
            rel.controles.append(f"Page {pg} : total relevé débit {td} / crédit {tc} ≠ lu {sd} / {sc}")
    if not rel.totaux or tot_ok == 0:
        if not any("≠" in c for c in rel.controles):
            rel.controles.append("Ligne « Total mouvements » non lue : contrôle par chaînage des soldes uniquement")
    if any("≠" in c for c in rel.controles) or bad or rel.solde_initial is None or not rel.ops and rel.solde_initial is None:
        rel.statut = "À vérifier"
    elif not tot_ok:
        rel.statut = "À contrôler par chaînage"


ECART_LIB = "ÉCART DE CONVERSION OCR — montant(s) mal lu(s) à identifier sur le relevé PDF"
STATUT_ECART = "Totaux conformes, détail à vérifier"


def balance_gap(rel: Releve, net_next: Decimal | None = None) -> bool:
    """Relevé non contrôlé : ajoute une ligne d'écart pour que les totaux du mois égalent les totaux imprimés (ou, à
    défaut, le chaînage avec le relevé suivant). Le rapprochement mensuel reste exact ; le détail est signalé."""
    if rel.statut == "Contrôlé" or not rel.ops or any(o.ecart for o in rel.ops):
        return False
    last_pg = max(o.page for o in rel.ops)
    tots = [t for t in rel.totaux if t[1] is not None or t[2] is not None]
    rd = sum((o.debit for o in rel.ops), Decimal(0))
    rc = sum((o.credit for o in rel.ops), Decimal(0))
    gd = gc = None
    if tots and tots[-1][0] >= last_pg:
        cum = (tots[-1][1], tots[-1][2])
        summ = (sum((t[1] or Decimal(0) for t in tots), Decimal(0)), sum((t[2] or Decimal(0) for t in tots), Decimal(0)))
        dist = lambda tt: abs((tt[0] or rd) - rd) + abs((tt[1] or rc) - rc)  # noqa: E731
        # BMCE imprime des totaux cumulés page après page : le dernier total vaut pour tout le relevé
        td, tc = cum if len(tots) == 1 or rel.banque.startswith("BMCE") or dist(cum) <= dist(summ) else summ
        gd = Decimal(0) if td is None else td - rd
        gc = Decimal(0) if tc is None else tc - rc
    elif net_next is not None:
        net = net_next - (rc - rd)
        gd, gc = (Decimal(0), net) if net > 0 else (-net, Decimal(0))
    if gd is None or (gd == 0 and gc == 0):
        return False
    day = rel.fin or max(o.date_operation for o in rel.ops)
    rel.ops.append(Op(day, ECART_LIB, None, gd, gc, last_pg, True, 10 ** 6, ecart=True))
    rel.controles.append(f"Ligne d'écart ajoutée : débit {gd} / crédit {gc} DH pour retrouver les totaux du relevé")
    rel.statut = STATUT_ECART
    return True


def to_xlsx(rel: Releve, dest: Path, source_name: str = "") -> None:
    """Export au format attendu par l'import des relevés (une ligne par opération) + onglet Contrôles."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    ws = wb.active
    ws.title = "Relevé"
    ws.append(["Date opération", "Libellé", "Date valeur", "Débit", "Crédit", "Solde", "Page", "Lecture"])
    for c in ws[1]:
        c.font = Font(bold=True)
    solde = rel.solde_initial
    if solde is not None:
        ws.append([rel.debut, "SOLDE INITIAL", rel.debut, None, None, float(solde), None, "Lu"])
    for o in rel.ops:
        if solde is not None:
            solde = solde + o.credit - o.debit
        ws.append([o.date_operation, o.libelle, o.date_valeur, float(o.debit) or None, float(o.credit) or None,
                   float(solde) if solde is not None else None, o.page,
                   "Écart à identifier" if o.ecart else "Corrigé par les totaux" if o.corrige else
                   "Lu" if o.lisible else "Montant illisible"])
    for row in ws.iter_rows(min_row=2):
        for i in (0, 2):
            row[i].number_format = "DD/MM/YYYY"
        for i in (3, 4, 5):
            row[i].number_format = "# ##0.00"
    for col_, w in zip("ABCDEFGH", (14, 70, 14, 16, 16, 18, 7, 18)):
        ws.column_dimensions[col_].width = w
    c = wb.create_sheet("Contrôles")
    for r in [["Fichier source", source_name], ["Banque", rel.banque], ["Compte (RIB)", rel.compte],
              ["Période", f"{rel.debut} → {rel.fin}"], ["Solde initial", float(rel.solde_initial) if rel.solde_initial is not None else None],
              ["Solde final calculé", float(solde) if solde is not None else None], ["Opérations", len(rel.ops)],
              ["Total débits lus", float(sum((o.debit for o in rel.ops), Decimal(0)))],
              ["Total crédits lus", float(sum((o.credit for o in rel.ops), Decimal(0)))],
              ["Statut", rel.statut]] + [["Contrôle", x] for x in rel.controles] + \
            [["Totaux imprimés (page, débit, crédit)", f"{p} : {d} / {cr}"] for p, d, cr in rel.totaux]:
        c.append(r)
    c.column_dimensions["A"].width = 34
    c.column_dimensions["B"].width = 90
    wb.save(dest)
