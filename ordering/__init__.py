"""Extensible print & greeting-card ordering adapters.

This package defines a small provider interface (`CardOrderProvider`) and
example adapters showing where to hook up external print-on-demand APIs
(Gelato) as well as a generic export/B2B hook (`PrintLabExportProvider`)
for photo labs without a public self-serve REST API.
"""
from .base import CardAssets, CardOrderProvider, OrderResult, Recipient
from .providers import (
    PROVIDERS,
    GelatoProvider,
    PrintLabExportProvider,
    get_provider,
)

__all__ = [
    "CardAssets",
    "CardOrderProvider",
    "GelatoProvider",
    "OrderResult",
    "PROVIDERS",
    "PrintLabExportProvider",
    "Recipient",
    "get_provider",
]
