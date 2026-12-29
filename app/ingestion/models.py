from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import date
from decimal import Decimal


@dataclass
class Entry:
    """Ligne d'écriture normalisée du Grand Livre."""
    line_no: int
    account: str
    date: date
    journal: str
    piece: str
    libelle: str
    lettrage: str
    debit: Decimal
    credit: Decimal
    date_piece: date | None = None
    date_echeance: date | None = None
    account_label: str = ""

    @property
    def amount(self) -> Decimal:
        """Montant signé (débit positif)."""
        return self.debit - self.credit

    @property
    def piece_key(self) -> str:
        # Les numéros de pièce Sage repartent selon les journaux/mois : clé = journal|mois|pièce
        return f"{self.journal}|{self.date.year:04d}{self.date.month:02d}|{self.piece}"

    def to_dict(self) -> dict:
        d = asdict(self)
        for k in ("date", "date_piece", "date_echeance"):
            d[k] = d[k].isoformat() if d[k] else None
        d["debit"] = str(self.debit)
        d["credit"] = str(self.credit)
        return d


@dataclass
class BankLine:
    line_no: int
    date_operation: date
    date_valeur: date | None
    libelle: str
    debit: Decimal      # sortie de fonds
    credit: Decimal     # entrée de fonds
    solde: Decimal | None = None
    reference: str = ""

    @property
    def amount(self) -> Decimal:
        """Montant signé du point de vue de l'entreprise (entrée positive)."""
        return self.credit - self.debit

    def to_dict(self) -> dict:
        d = asdict(self)
        d["date_operation"] = self.date_operation.isoformat()
        d["date_valeur"] = self.date_valeur.isoformat() if self.date_valeur else None
        for k in ("debit", "credit", "solde"):
            d[k] = None if d[k] is None else str(d[k])
        return d


@dataclass
class ParseReport:
    source: str
    fmt: str
    encoding: str | None = None
    mapping: dict = field(default_factory=dict)
    rows_total: int = 0
    rows_kept: int = 0
    skipped: dict = field(default_factory=dict)   # raison -> nombre
    warnings: list = field(default_factory=list)
    quality: list = field(default_factory=list)   # anomalies de qualité d'import

    def skip(self, reason: str):
        self.skipped[reason] = self.skipped.get(reason, 0) + 1
