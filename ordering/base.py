"""Core data models and base interface for card ordering providers."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


COUNTRY_CODES = {
    "schweiz": "CH",
    "switzerland": "CH",
    "suisse": "CH",
    "svizzera": "CH",
    "deutschland": "DE",
    "germany": "DE",
    "österreich": "AT",
    "oesterreich": "AT",
    "austria": "AT",
    "frankreich": "FR",
    "france": "FR",
    "italien": "IT",
    "italia": "IT",
    "italy": "IT",
    "liechtenstein": "LI",
    "spanien": "ES", "spain": "ES",
    "portugal": "PT",
    "niederlande": "NL", "netherlands": "NL",
    "belgien": "BE", "belgium": "BE",
    "luxemburg": "LU", "luxembourg": "LU",
    "grossbritannien": "GB", "großbritannien": "GB", "vereinigtes königreich": "GB", "united kingdom": "GB",
    "england": "GB", "schottland": "GB", "scotland": "GB",
    "irland": "IE", "ireland": "IE",
    "dänemark": "DK", "denmark": "DK",
    "schweden": "SE", "sweden": "SE",
    "norwegen": "NO", "norway": "NO",
    "finnland": "FI", "finland": "FI",
    "polen": "PL", "poland": "PL",
    "tschechien": "CZ", "czechia": "CZ",
    "griechenland": "GR", "greece": "GR",
    "ungarn": "HU", "hungary": "HU",
    "slowakei": "SK", "slovakia": "SK",
    "slowenien": "SI", "slovenia": "SI",
    "kroatien": "HR", "croatia": "HR",
    "rumänien": "RO", "romania": "RO",
    "bulgarien": "BG", "bulgaria": "BG",
    "serbien": "RS", "serbia": "RS",
    "estland": "EE", "estonia": "EE",
    "lettland": "LV", "latvia": "LV",
    "litauen": "LT", "lithuania": "LT",
    "island": "IS", "iceland": "IS",
    "malta": "MT",
    "zypern": "CY", "cyprus": "CY",
    "monaco": "MC",
    "usa": "US", "vereinigte staaten von amerika": "US", "vereinigte staaten": "US", "united states": "US",
    "kanada": "CA", "canada": "CA",
    "australien": "AU", "australia": "AU",
    "neuseeland": "NZ", "new zealand": "NZ",
}


def _to_iso_country(value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        return "CH"
    if len(cleaned) == 2 and cleaned.isalpha():
        return cleaned.upper()
    code = COUNTRY_CODES.get(cleaned.lower())
    if code is None:  # never guess: a wrong code sends the card to the wrong country
        raise ValueError(f"Unknown country {value!r}: use the two-letter ISO code or add it to COUNTRY_CODES")
    return code


@dataclass(frozen=True)
class Recipient:
    """Postal recipient for a personalized Christmas card."""

    first_name: str
    last_name: str
    street: str
    postal_code: str
    city: str
    country_code: str = "CH"
    email: str = ""
    phone: str = ""
    state: str = ""  # required for US addresses, e.g. "TX"

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip()

    @classmethod
    def from_csv_row(cls, row: dict[str, str]) -> "Recipient":
        return cls(
            first_name=row["vorname"].strip(),
            last_name=row["nachname"].strip(),
            street=" ".join(row["strasse"].split()),
            postal_code=row["plz"].strip(),
            city=row["ort"].strip(),
            country_code=_to_iso_country(row.get("land", "CH")),
            email=row.get("email", "").strip(),
            phone=row.get("telefon", "").strip(),
            state=row.get("staat", "").strip(),
        )


@dataclass(frozen=True)
class CardAssets:
    """Local print files (and optional publicly hosted URLs) for one card."""

    front_path: Path
    inside_path: Path
    pdf_path: Path | None = None
    front_url: str | None = None
    inside_url: str | None = None
    pdf_url: str | None = None

    def validate_files(self) -> list[str]:
        """Return a list of missing-file errors (empty list means valid)."""
        errors: list[str] = []
        for label, path in [("front", self.front_path), ("inside", self.inside_path)]:
            if not path.exists():
                errors.append(f"Missing {label} artwork: {path}")
        if self.pdf_path is not None and not self.pdf_path.exists():
            errors.append(f"Missing PDF artwork: {self.pdf_path}")
        return errors


@dataclass
class OrderResult:
    """Normalized response returned by every provider."""

    provider: str
    recipient: str
    status: str
    dry_run: bool
    order_id: str | None = None
    message: str = ""
    payload: dict[str, Any] = field(default_factory=dict)


class CardOrderProvider(ABC):
    """Base class to subclass when adding a new print/mail API.

    To add another service (for example Stannp, Print.one, Cloudprinter, or a
    custom B2B lab endpoint):
      1. Subclass `CardOrderProvider` in `ordering/providers.py`.
      2. Implement `build_payload()` and `submit_order()`.
      3. Register the class in `PROVIDERS`.
    """

    name: str = ""
    supports_public_api: bool = False

    def validate_assets(self, assets: CardAssets) -> list[str]:
        """Check file existence and optional provider-specific print specs."""
        return assets.validate_files()

    @abstractmethod
    def build_payload(
        self,
        recipient: Recipient,
        assets: CardAssets,
        *,
        quantity: int = 1,
        reference: str = "",
    ) -> dict[str, Any]:
        """Build the provider-specific JSON order payload or export manifest."""

    @abstractmethod
    def submit_order(
        self,
        recipient: Recipient,
        assets: CardAssets,
        *,
        quantity: int = 1,
        reference: str = "",
        dry_run: bool = True,
    ) -> OrderResult:
        """Validate, build, and (unless `dry_run=True`) submit the order."""
