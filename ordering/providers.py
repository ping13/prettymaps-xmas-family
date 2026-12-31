"""Example print-provider adapters (Gelato and generic photo-lab export; Prodigi: see prodigi_orders.py).

Notes on provider API availability:
- Prodigi & Gelato offer public self-serve REST APIs with sandbox / draft modes
  and European/Swiss fulfillment. Both expect artwork to be reachable via HTTPS
  URLs (e.g. a presigned S3 / Cloudflare R2 / GCS URL) or pre-uploaded assets.
- Many consumer photo labs (such as traditional Swiss/European retail photo
  printers) do NOT offer a public self-serve REST API for consumer orders (only
  web/desktop/mobile editors, or contract-based B2B integrations). The generic
  `PrintLabExportProvider` validates 300 DPI print specs and emits a clean
  manifest showing where a B2B endpoint or upload step can be plugged in.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import requests

from .base import CardAssets, CardOrderProvider, OrderResult, Recipient


# ---------------------------------------------------------------------------
# 1. Gelato (v4 Orders REST API — localized European/Swiss fulfillment)
#    Docs: https://dashboard.gelato.com/docs/
# ---------------------------------------------------------------------------
class GelatoProvider(CardOrderProvider):
    """Order greeting cards via the Gelato v4 Orders REST API.

    Environment variables:
      - GELATO_API_KEY:     API key from the Gelato dashboard
      - GELATO_PRODUCT_UID: Product UID from Gelato's Product Catalog API
    """

    name = "gelato"
    supports_public_api = True
    endpoint = "https://order.gelatoapis.com/v4/orders"
    # Gelato sells folded cards only in packs of 10 with the same design, see
    # https://support.gelato.com/en/articles/8996275-is-it-possible-to-sell-individual-cards-or-variable-card-decks
    min_copies = 10

    def __init__(
        self,
        api_key: str | None = None,
        product_uid: str | None = None,
        currency: str = "CHF",
        order_type: str = "draft",  # "draft" for manual approval, "order" to charge immediately
    ) -> None:
        self.api_key = api_key or os.getenv("GELATO_API_KEY", "")
        self.product_uid = product_uid or os.getenv(
            "GELATO_PRODUCT_UID",
            "cards_pf_a6_pt_350-gsm-coated-silk_cl_4-4_hor",  # replace with live UID from Product API
        )
        self.currency = currency
        self.order_type = order_type

    def build_payload(
        self,
        recipient: Recipient,
        assets: CardAssets,
        *,
        quantity: int = 1,
        reference: str = "",
    ) -> dict[str, Any]:
        # EXPAND HERE: Gelato expects a multi-page print-ready PDF matching the
        # selected product's trim + bleed template. You can combine `vorderseite`
        # and `innenseite` into a PDF and upload it to a public/presigned URL.
        file_url = assets.pdf_url or assets.front_url or f"https://example.invalid/upload/{assets.front_path.name}"
        ref = reference or f"xmas-{recipient.first_name}-{recipient.last_name}".lower().replace(" ", "-")

        return {
            "orderType": self.order_type,
            "orderReferenceId": ref,
            "customerReferenceId": ref,
            "currency": self.currency,
            "shipmentMethodUid": "normal",
            "shippingAddress": {
                "firstName": recipient.first_name,
                "lastName": recipient.last_name,
                "addressLine1": recipient.street,
                "postCode": recipient.postal_code,
                "city": recipient.city,
                "country": recipient.country_code,
                **({"state": recipient.state} if recipient.state else {}),
                "email": recipient.email or "sender@example.com",
                "phone": recipient.phone,
            },
            "items": [
                {
                    "itemReferenceId": f"{ref}-item-1",
                    "productUid": self.product_uid,
                    "quantity": quantity,
                    "files": [{"type": "default", "url": file_url}],
                }
            ],
        }

    def submit_order(
        self,
        recipient: Recipient,
        assets: CardAssets,
        *,
        quantity: int = 1,
        reference: str = "",
        dry_run: bool = True,
    ) -> OrderResult:
        errors = self.validate_assets(assets)
        payload = self.build_payload(recipient, assets, quantity=quantity, reference=reference)
        if errors:
            return OrderResult(
                provider=self.name,
                recipient=recipient.full_name,
                status="validation_error",
                dry_run=dry_run,
                message="; ".join(errors),
                payload=payload,
            )
        if dry_run:
            return OrderResult(
                provider=self.name,
                recipient=recipient.full_name,
                status="dry_run",
                dry_run=True,
                message=f"Would POST to {self.endpoint} (set GELATO_API_KEY and pass --live to send)."
                + (f" NOTE: at least {self.min_copies} copies of the same design are required."
                   if quantity < self.min_copies else ""),
                payload=payload,
            )
        if not self.api_key:
            raise RuntimeError("GELATO_API_KEY is required for --live orders.")
        if quantity < self.min_copies:
            raise RuntimeError(f"Gelato needs at least {self.min_copies} identical cards per design (--copies).")
        if not (assets.pdf_url or assets.front_url):
            raise RuntimeError("Provide --asset-base-url (or hosted PDF URL) before sending --live Gelato orders.")

        resp = requests.post(
            self.endpoint,
            headers={"X-API-KEY": self.api_key, "Content-Type": "application/json"},
            json=payload,
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()
        return OrderResult(
            provider=self.name,
            recipient=recipient.full_name,
            status=data.get("fulfillmentStatus", self.order_type),
            dry_run=False,
            order_id=data.get("id"),
            message="Order created in Gelato.",
            payload=data,
        )


# ---------------------------------------------------------------------------
# 2. Generic photo-lab export (spec validation + manifest / B2B expansion hook)
# ---------------------------------------------------------------------------
class PrintLabExportProvider(CardOrderProvider):
    """Validator & order manifest hook for folded 20 x 10 cm greeting cards.

    Use this adapter for consumer photo labs that do not expose a public
    self-serve REST API, or as a starting point for a contract-based B2B lab
    integration.
    """

    name = "print-lab"
    supports_public_api = False
    product_label = "Folded greeting card (landscape, 20 x 10 cm closed / 20 x 20 cm open)"
    expected_front_px: tuple[int, int] | None = (2362, 1181)  # 200 x 100 mm @ 300 DPI
    expected_inside_px: tuple[int, int] | None = (2362, 2362)  # 200 x 200 mm @ 300 DPI
    notes = (
        "Validates 300 DPI folded-card dimensions and exports a manifest for manual "
        "upload to a consumer photo lab, or plug a custom B2B endpoint into submit_order()."
    )

    def validate_assets(self, assets: CardAssets) -> list[str]:
        errors = super().validate_assets(assets)
        if errors:
            return errors
        from PIL import Image

        for label, path, expected in [
            ("front", assets.front_path, self.expected_front_px),
            ("inside", assets.inside_path, self.expected_inside_px),
        ]:
            if expected is None:
                continue
            with Image.open(path) as im:
                if im.size != expected:
                    errors.append(
                        f"{self.name} {label} size is {im.size[0]}x{im.size[1]} px "
                        f"(expected {expected[0]}x{expected[1]} px at 300 DPI)"
                    )
        return errors

    def build_payload(
        self,
        recipient: Recipient,
        assets: CardAssets,
        *,
        quantity: int = 1,
        reference: str = "",
    ) -> dict[str, Any]:
        return {
            "provider": self.name,
            "product": self.product_label,
            "reference": reference or recipient.full_name,
            "quantity": quantity,
            "recipient": {
                "name": recipient.full_name,
                "street": recipient.street,
                "postal_code": recipient.postal_code,
                "city": recipient.city,
                "country_code": recipient.country_code,
            },
            "files": {
                "front": str(assets.front_path),
                "inside": str(assets.inside_path),
            },
            "notes": self.notes,
        }

    def submit_order(
        self,
        recipient: Recipient,
        assets: CardAssets,
        *,
        quantity: int = 1,
        reference: str = "",
        dry_run: bool = True,
    ) -> OrderResult:
        errors = self.validate_assets(assets)
        payload = self.build_payload(recipient, assets, quantity=quantity, reference=reference)
        if errors:
            return OrderResult(
                provider=self.name,
                recipient=recipient.full_name,
                status="validation_error",
                dry_run=dry_run,
                message="; ".join(errors),
                payload=payload,
            )

        # EXPAND HERE: if you have a commercial B2B partner API contract with
        # a photo lab (or a custom upload pipeline), send `payload` and the
        # validated JPG/PNG files here when `dry_run` is False.
        if not dry_run:
            manifest_path = assets.front_path.parent / f"order_{self.name}.json"
            manifest_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            return OrderResult(
                provider=self.name,
                recipient=recipient.full_name,
                status="manifest_exported",
                dry_run=False,
                message=f"Validated specs and wrote {manifest_path.name}. {self.notes}",
                payload=payload,
            )

        return OrderResult(
            provider=self.name,
            recipient=recipient.full_name,
            status="dry_run",
            dry_run=True,
            message=f"Specs OK. {self.notes}",
            payload=payload,
        )


PROVIDERS: dict[str, type[CardOrderProvider]] = {
    "gelato": GelatoProvider,
    "print-lab": PrintLabExportProvider,
}


def get_provider(name: str, **kwargs: Any) -> CardOrderProvider:
    key = name.lower().strip()
    if key not in PROVIDERS:
        raise ValueError(f"Unknown provider {name!r}. Choose from: {', '.join(PROVIDERS)}")
    return PROVIDERS[key](**kwargs)
