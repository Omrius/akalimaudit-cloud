"""Regroupement des écritures en pièces comptables et classification par contenu.

La classification se fait sur la nature des comptes mouvementés (et non sur le code journal,
qui varie d'une société à l'autre : BQ1, AWB3, VT, ACI...).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal

from app.core.config import starts
from app.core.money import ZERO
from app.ingestion.models import Entry

AN_JOURNALS = {"RAN", "AN", "ANOU", "A-N"}


@dataclass
class Piece:
    key: str
    lines: list[Entry] = field(default_factory=list)
    kind: str = "od"           # achat | vente | reglement | od_tva | an | od
    merged_from: list[str] = field(default_factory=list)

    @property
    def journal(self) -> str:
        return self.lines[0].journal

    @property
    def date(self):
        return min(l.date for l in self.lines)

    @property
    def libelle(self) -> str:
        return self.lines[0].libelle

    @property
    def piece(self) -> str:
        return self.lines[0].piece

    @property
    def balance(self) -> Decimal:
        return sum((l.debit - l.credit for l in self.lines), ZERO)

    def sum(self, prefixes, exclude=()) -> Decimal:
        """Somme signée (débit +) des lignes dont le compte commence par un des préfixes."""
        return sum((l.debit - l.credit for l in self.lines
                    if starts(l.account, prefixes) and not starts(l.account, exclude)), ZERO)

    def has(self, prefixes) -> bool:
        return any(starts(l.account, prefixes) for l in self.lines)

    def ref(self) -> dict:
        return {"journal": self.journal, "piece": self.piece, "date": self.date.isoformat(),
                "libelle": self.libelle, "lignes": [l.line_no for l in self.lines]}


def classify(p: Piece, rules: dict) -> str:
    t = rules["tva"]
    bank = rules["banque"]["prefixes_comptes"] + ["516"]
    tiers_f = rules["loi_69_21"]["prefixes_fournisseurs"]
    tiers_c = rules["loi_69_21"]["prefixes_clients"]
    tva_accounts = t["comptes"]["tva_recuperable_tous"] + t["comptes"]["tva_facturee"] + \
        t["comptes"]["credit_tva"] + t["comptes"]["tva_due"]
    if p.journal in AN_JOURNALS:
        return "an"
    if p.has(bank):
        return "reglement"
    if all(starts(l.account, tva_accounts) for l in p.lines):
        return "od_tva"
    if p.has(tiers_f) and p.has(t["prefixes_base_achat"]):
        return "achat"
    if p.has(tiers_c) and p.has(t["prefixes_base_vente"]):
        return "vente"
    if p.journal in t["journaux_achats"] and p.has(t["prefixes_base_achat"]):
        return "achat"
    if p.journal in t["journaux_ventes"] and p.has(t["prefixes_base_vente"]):
        return "vente"
    return "od"


def build_pieces(entries: list[Entry], rules: dict, tol: Decimal = Decimal("0.01")) -> tuple[list[Piece], list[dict]]:
    """Construit les pièces ; fusionne les pièces scindées (même journal/date/libellé, équilibrées ensemble).

    Retourne (pièces, anomalies_qualité).
    """
    groups: dict[str, Piece] = {}
    for e in entries:
        groups.setdefault(e.piece_key, Piece(key=e.piece_key)).lines.append(e)
    pieces = list(groups.values())
    issues: list[dict] = []

    unbalanced = [p for p in pieces if abs(p.balance) > tol and p.journal not in AN_JOURNALS]
    by_sig = defaultdict(list)
    for p in unbalanced:
        by_sig[(p.journal, p.date, p.libelle.strip().upper())].append(p)
    merged_keys = set()
    for sig, ps in by_sig.items():
        if len(ps) > 1 and abs(sum((p.balance for p in ps), ZERO)) <= tol:
            base = ps[0]
            for other in ps[1:]:
                base.lines.extend(other.lines)
                base.merged_from.append(other.key)
                merged_keys.add(other.key)
            base.merged_from.insert(0, base.key)
            issues.append({
                "code": "GL_PIECE_SCINDEE", "categorie": "Qualité GL", "criticite": "Faible",
                "message": f"Écriture « {base.libelle} » répartie sur {len(ps)} numéros de pièce ({', '.join(p.piece for p in ps)}) — rattachées entre elles",
                "details": base.ref(), "fingerprint": "SCINDEE|" + "|".join(sorted(p.key for p in ps)),
            })
    pieces = [p for p in pieces if p.key not in merged_keys]
    for p in pieces:
        p.kind = classify(p, rules)
        # Contrôle d'équilibre limité aux factures : les exports Sage peuvent omettre les
        # contreparties centralisées (banque, OD de TVA), ce qui rendrait le contrôle bruyant.
        if abs(p.balance) > tol and p.kind in ("achat", "vente"):
            issues.append({
                "code": "GL_PIECE_DESEQUILIBREE", "categorie": "Qualité GL", "criticite": "Moyenne",
                "message": f"Pièce {p.journal} n°{p.piece} du {p.date:%d/%m/%Y} déséquilibrée de {p.balance} DH",
                "details": {**p.ref(), "ecart": str(p.balance)}, "fingerprint": "DESEQ|" + p.key,
            })
    return pieces, issues
