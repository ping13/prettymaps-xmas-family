#!/usr/bin/env python
"""Example CLI demonstrating how to wire rendered cards into a print/ordering API.

To order at Prodigi use prodigi_orders.py instead.

Runs in --dry-run mode by default (prints the exact API payload / manifest
without placing any order or charging anything).

Examples:
    # Validate print specs for folded 20x10 cm cards (2362x1181 front, 2362x2362 inside @ 300 DPI)
    .venv-pm/bin/python order_cards.py empfaenger.example.csv \\
        --cards-dir examples --only "Wilhelm Tell" --provider print-lab

    # Inspect a Gelato v4 draft order payload with hosted artwork URLs
    .venv-pm/bin/python order_cards.py empfaenger.example.csv \\
        --cards-dir examples --skip-missing --provider gelato \\
        --asset-base-url https://cdn.example.com/xmas-cards
"""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from batch_cards import filter_rows, load_recipients, recipient_folder_name
from ordering import CardAssets, PROVIDERS, Recipient, get_provider

HERE = Path(__file__).resolve().parent


def resolve_path(p: str) -> Path:
    path = Path(p)
    return path if path.is_absolute() or path.exists() else HERE / path


def assets_for_recipient(
    cards_dir: Path,
    recipient: Recipient,
    folder_name: str,
    asset_base_url: str | None = None,
) -> CardAssets:
    folder = cards_dir / folder_name
    front = folder / "vorderseite.jpg"
    inside = folder / "innenseite.jpg"
    if (folder / "aussen.jpg").exists():  # klappkarte.py: flat sheets of all four panels
        front, inside = folder / "aussen.jpg", folder / "innen.jpg"
    pdf = folder / "karte.pdf"

    front_url = inside_url = pdf_url = None
    if asset_base_url:
        base = asset_base_url.rstrip("/")
        front_url = f"{base}/{folder_name}/{front.name}"
        inside_url = f"{base}/{folder_name}/{inside.name}"
        if pdf.exists():
            pdf_url = f"{base}/{folder_name}/{pdf.name}"

    return CardAssets(
        front_path=front,
        inside_path=inside,
        pdf_path=pdf if pdf.exists() else None,
        front_url=front_url,
        inside_url=inside_url,
        pdf_url=pdf_url,
    )


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("csv", nargs="?", default="empfaenger.example.csv", help="semicolon-separated recipients CSV")
    p.add_argument("--cards-dir", default="examples", help="directory containing <Vorname>_<Nachname>/ folders")
    p.add_argument("--provider", choices=sorted(PROVIDERS), default="gelato")
    p.add_argument("--copies", type=int, default=1, help="number of copies per recipient")
    p.add_argument("--only", help="process only rows matching name, folder slug, or city")
    p.add_argument(
        "--skip-missing",
        action="store_true",
        help="skip recipients whose rendered card folder does not exist yet in --cards-dir",
    )
    p.add_argument("--asset-base-url", help="public HTTPS base URL where rendered card folders are hosted")
    p.add_argument(
        "--live",
        action="store_true",
        help="actually send API requests (or write manifests for print-lab). Off by default (dry-run).",
    )
    args = p.parse_args()

    csv_path = resolve_path(args.csv)
    cards_dir = resolve_path(args.cards_dir)
    provider = get_provider(args.provider)

    rows, errors = load_recipients(csv_path)
    if errors:
        raise SystemExit("\n".join(f"ERROR: {e}" for e in errors))
    rows = filter_rows(rows, args.only, None)

    results = []
    for row in rows:
        recipient = Recipient.from_csv_row(row)
        folder_name = recipient_folder_name(row)
        assets = assets_for_recipient(cards_dir, recipient, folder_name, asset_base_url=args.asset_base_url)
        if args.skip_missing and not (cards_dir / folder_name).exists():
            continue
        res = provider.submit_order(
            recipient,
            assets,
            quantity=args.copies,
            dry_run=not args.live,
        )
        results.append(asdict(res))

    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
