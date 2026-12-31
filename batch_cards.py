#!/usr/bin/env python
"""Batch-render personalized map Christmas cards for a list of recipients in a CSV.

Examples:
    # 1. Validate the CSV without downloading maps or rendering
    .venv-pm/bin/python batch_cards.py empfaenger.example.csv --validate-only

    # 2. Test-render a single recipient from the CSV
    .venv-pm/bin/python batch_cards.py empfaenger.example.csv --only "Wilhelm Tell" --out karten

    # 3. Render the full CSV in parallel (folded 20 x 10 cm cards)
    .venv-pm/bin/python batch_cards.py empfaenger.csv --out karten --jobs 3

    # 4. Render the family photo Klappkarte with a personal map on the back
    .venv-pm/bin/python batch_cards.py empfaenger.csv --format klappkarte --out karten_2027

    # 5. Render A6 portrait postcards instead of folded cards
    .venv-pm/bin/python batch_cards.py empfaenger.csv --format a6 --out karten_a6 --jobs 3

CSV format (semicolon or comma separated, UTF-8):
    Required columns: vorname;nachname;strasse;plz;ort
    Optional columns: land (default: Schweiz), staat (US state, e.g. TX), gruss, wunsch, radius,
                      anrede (klappkarte: salutation in the text, e.g. "Liebe Heidi")

Output:
    folded format: <out>/<Vorname>_<Nachname>/{vorderseite,innenseite}.{jpg,png}, vorschau.png
                   <out>/uebersicht.jpg (contact sheet of all rendered fronts)
    klappkarte:    <out>/<Vorname>_<Nachname>/karte.pdf, {aussen,innen}.jpg, seite1..4.jpg, vorschau.jpg
                   <out>/uebersicht.jpg (contact sheet of all maps)
    a6 format:     <out>/<Vorname>_<Nachname>/karte_{vorne,hinten}.{pdf,png}, karte_vorschau.png
                   <out>/uebersicht.jpg

Existing recipient folders are skipped automatically so interrupted runs can
resume cleanly (pass --force to re-render existing cards).

To validate specs or submit rendered cards to a print API (Prodigi, Gelato) or
export print-lab manifests, see `order_cards.py` and `ordering/`.
"""
from __future__ import annotations

import argparse
import csv
import re
import traceback
import unicodedata
from argparse import Namespace
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
REQUIRED_COLUMNS = ("vorname", "nachname", "strasse", "plz", "ort")


def slug(s: str) -> str:
    """Convert a name into a safe ASCII folder segment."""
    replacements = {
        "ä": "ae", "ö": "oe", "ü": "ue",
        "Ä": "Ae", "Ö": "Oe", "Ü": "Ue",
        "ß": "ss",
    }
    for src, dst in replacements.items():
        s = s.replace(src, dst)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")


def recipient_folder_name(row: dict[str, str]) -> str:
    return f"{slug(row['vorname'].strip())}_{slug(row['nachname'].strip())}"


def load_recipients(csv_path: Path, delimiter: str | None = None) -> tuple[list[dict[str, str]], list[str]]:
    """Read recipients from a CSV file and return `(rows, validation_errors)`."""
    from ordering.base import _to_iso_country

    raw = csv_path.read_text(encoding="utf-8-sig")
    if not raw.strip():
        return [], [f"CSV file is empty: {csv_path}"]

    if delimiter is None:
        first_line = raw.splitlines()[0]
        delimiter = ";" if first_line.count(";") >= first_line.count(",") else ","

    reader = csv.DictReader(raw.splitlines(), delimiter=delimiter)
    if not reader.fieldnames:
        return [], [f"CSV file has no header row: {csv_path}"]

    fieldnames = [f.strip().lower() for f in reader.fieldnames if f is not None]
    errors: list[str] = []
    missing = [col for col in REQUIRED_COLUMNS if col not in fieldnames]
    if missing:
        errors.append(f"Missing required column(s): {', '.join(missing)} (found: {', '.join(fieldnames)})")
        return [], errors

    rows: list[dict[str, str]] = []
    seen_folders: dict[str, int] = {}
    for idx, raw_row in enumerate(reader, start=2):
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw_row.items() if k is not None}
        if not any(row.values()):
            continue  # skip blank lines
        empty_cols = [col for col in REQUIRED_COLUMNS if not row.get(col)]
        if empty_cols:
            errors.append(f"Row {idx}: missing value for {', '.join(empty_cols)}")
            continue
        if row.get("radius"):
            try:
                if float(row["radius"]) <= 0:
                    raise ValueError
            except ValueError:
                errors.append(f"Row {idx}: invalid radius {row['radius']!r} (must be a positive number)")
                continue
        try:
            country = _to_iso_country(row.get("land", ""))
        except ValueError as e:
            errors.append(f"Row {idx}: {e}")
            continue
        if country == "US" and not re.fullmatch(r"[A-Z]{2}", row.get("staat", "")):
            errors.append(f"Row {idx}: US addresses need the two-letter state in column 'staat' (e.g. TX)")
            continue
        folder = recipient_folder_name(row)
        if folder in seen_folders:
            errors.append(f"Row {idx}: duplicate output folder {folder!r} (same as row {seen_folders[folder]})")
        seen_folders[folder] = idx
        rows.append(row)

    if not rows and not errors:
        errors.append(f"No recipient rows found in {csv_path}")
    return rows, errors


def build_address(row: dict[str, str], default_country: str = "Schweiz") -> tuple[str, str]:
    street = " ".join(row["strasse"].split())
    place = f"{row['plz'].strip()} {row['ort'].strip()}"
    if row.get("staat"):
        place = f"{row['ort'].strip()}, {row['staat']} {row['plz'].strip()}"
    country = row.get("land", "").strip() or default_country
    return street, f"{street}, {place}, {country}"


def render_one(
    row: dict[str, str],
    out_root: str,
    radius: float,
    year: int,
    force: bool,
    card_format: str = "folded",
    default_country: str = "Schweiz",
    klapp: dict | None = None,
) -> str:
    if card_format == "klappkarte":
        return render_klappkarte(row, out_root, radius, force, default_country, **(klapp or {}))

    import osmnx as ox
    import weihnachtskarte as folded_card
    import xmas_card as base

    name = row["vorname"].strip()
    folder = Path(out_root) / recipient_folder_name(row)
    sentinel = folder / ("karte_vorne.png" if card_format == "a6" else "vorderseite.jpg")
    if sentinel.exists() and not force:
        return f"skip  {folder.name}"

    folder.mkdir(parents=True, exist_ok=True)
    street, address = build_address(row, default_country=default_country)
    row_radius = float(row["radius"]) if row.get("radius") else radius
    greeting = row.get("gruss") or "Frohe Weihnachten,"
    wish = row.get("wunsch") or f"Herzliche Festtagsgrüsse & ein gutes neues Jahr {year + 1}"

    fonts = base.load_fonts()
    latlon = ox.geocode(address)

    if card_format == "a6":
        args = Namespace(
            name=name,
            address=address,
            label=street,
            place=f"{row['plz'].strip()} {row['ort'].strip()}",
            town=row["ort"].strip(),
            year=year,
            radius=row_radius,
            greeting=greeting,
            wish=wish,
            back_title="Frohe Festtage",
        )
        front, plot = base.render_front(args, fonts, latlon)
        base.save(front, folder, "karte_vorne")
        back = base.render_back(args, fonts, plot, latlon)
        base.save(back, folder, "karte_hinten")
        base.preview(folder)
    else:
        args = Namespace(
            name=name,
            address=address,
            stadt=None,
            label=street,
            town=row["ort"].strip(),
            year=year,
            radius=row_radius,
            greeting=greeting,
            wish=wish,
        )
        folded_card.save(folded_card.render_front(args, fonts, latlon), folder, "vorderseite")
        folded_card.save(folded_card.render_inside(args, fonts, latlon), folder, "innenseite")
        folded_card.preview(folder)

    return f"done  {folder.name}  ({latlon[0]:.5f}, {latlon[1]:.5f})"


def render_klappkarte(
    row: dict[str, str],
    out_root: str,
    radius: float,
    force: bool,
    default_country: str,
    config: str,
    size: str,
    bleed: float,
    flip_inside: bool,
    dummy: bool,
) -> str:
    """Family photo card: panels 1-3 from the TOML config, personal salutation, map on the back."""
    import klappkarte as kk

    folder = Path(out_root) / recipient_folder_name(row)
    if (folder / "karte.pdf").exists() and not force:
        return f"skip  {folder.name}"

    import osmnx as ox

    street, address = build_address(row, default_country=default_country)
    latlon = ox.geocode(address)
    cfg = kk.load_config(config)
    panel = kk.Panel(*kk.SIZES[size], bleed)
    person = {**row, "strasse": street, "name": f"{row['vorname']} {row['nachname']}"}
    back = kk.panel_back(cfg, panel, person, latlon, float(row.get("radius") or radius))
    kk.save_card(kk.render_inner(cfg, panel, person, dummy), back, panel, folder, flip_inside)
    return f"done  {folder.name}  ({latlon[0]:.5f}, {latlon[1]:.5f})"


def overview(out_root: Path, card_format: str = "folded") -> None:
    from PIL import Image

    # the klappkarte only differs on the back, so that is the side worth checking
    pattern = {"a6": "*/karte_vorne.png", "klappkarte": "*/seite4.jpg"}.get(card_format, "*/vorderseite.jpg")
    fronts = sorted(out_root.glob(pattern))
    if not fronts:
        return
    w, h = {"a6": (420, 590), "klappkarte": (800, 570)}.get(card_format, (800, 400))
    cols = 3
    rows = (len(fronts) + cols - 1) // cols
    pad = 30
    sheet = Image.new("RGB", (cols * (w + pad) + pad, rows * (h + pad) + pad), "#D9D3C5")
    for i, f in enumerate(fronts):
        im = Image.open(f).convert("RGB").resize((w, h), Image.LANCZOS)
        sheet.paste(im, (pad + (i % cols) * (w + pad), pad + (i // cols) * (h + pad)))
    sheet.save(out_root / "uebersicht.jpg", quality=90)


def filter_rows(rows: list[dict[str, str]], only: str | None, limit: int | None) -> list[dict[str, str]]:
    if only:
        needle = only.strip().lower()
        rows = [
            r for r in rows
            if needle in f"{r['vorname']} {r['nachname']}".lower()
            or needle in recipient_folder_name(r).lower()
            or needle in r["ort"].lower()
        ]
    if limit is not None:
        rows = rows[:limit]
    return rows


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("csv", nargs="?", default="empfaenger.example.csv", help="CSV file with recipients")
    p.add_argument("--out", default="karten", help="output directory (default: karten)")
    p.add_argument("--format", choices=("folded", "a6", "klappkarte"), default="folded",
                   help="card layout to render")
    p.add_argument("--config", default="klappkarte.toml", help="klappkarte: texts and photos (TOML)")
    p.add_argument("--size", choices=("7x5", "a5", "a6"), default="7x5", help="klappkarte: closed size")
    p.add_argument("--bleed", type=float, default=4.0, help="klappkarte: bleed in mm")
    p.add_argument("--innen-drehen", action="store_true", help="klappkarte: rotate inside sheet by 180 degrees")
    p.add_argument("--platzhalter", action="store_true", help="klappkarte: drawn example images instead of your own")
    p.add_argument("--delimiter", help="CSV delimiter (auto-detected ';' or ',' by default)")
    p.add_argument("--country", default="Schweiz", help="default country if CSV has no 'land' column")
    p.add_argument("--radius", type=float, default=650, help="default map radius in metres")
    p.add_argument("--year", type=int, default=2026, help="ignored for klappkarte (uses `jahr` in the config)")
    p.add_argument("--jobs", type=int, default=3, help="parallel worker processes (keep <= 3 for OSM politeness)")
    p.add_argument("--only", help="render only rows matching name, folder slug, or city (case-insensitive)")
    p.add_argument("--limit", type=int, help="render at most N recipients (useful for smoke tests)")
    p.add_argument("--validate-only", action="store_true", help="validate CSV and print planned outputs without rendering")
    p.add_argument("--force", action="store_true", help="re-render cards even if output files already exist")
    a = p.parse_args()

    csv_path = Path(a.csv)
    if not csv_path.exists():
        csv_path = HERE / a.csv
    if not csv_path.exists():
        raise SystemExit(f"CSV file not found: {a.csv}")

    rows, errors = load_recipients(csv_path, delimiter=a.delimiter)
    if errors:
        for err in errors:
            print(f"ERROR: {err}", flush=True)
        raise SystemExit(1)

    rows = filter_rows(rows, a.only, a.limit)
    if not rows:
        raise SystemExit("No recipients matched the given --only / --limit filter.")

    out_root = Path(a.out) if Path(a.out).is_absolute() else HERE / a.out

    if a.validate_only:
        print(f"CSV valid: {len(rows)} recipient(s) | format={a.format} | out={out_root}")
        for r in rows:
            _, addr = build_address(r, default_country=a.country)
            folder = recipient_folder_name(r)
            full_name = f"{r['vorname']} {r['nachname']}"
            print(f"  - {full_name:<20} -> {folder:<20} ({addr}) | {r.get('anrede') or 'no anrede, uses the general one'}")
        return

    klapp = None
    if a.format == "klappkarte":
        import klappkarte as kk

        cfg = kk.load_config(a.config)
        if not a.platzhalter and (missing := kk.check_photos(cfg)):
            raise SystemExit("\n".join(["Images missing (use --platzhalter for a layout test):", *missing]))
        if kk.map_kind(cfg) == "verbindung":
            kk.home_address(cfg)  # stop here if it is missing, not once per card
        klapp = dict(config=str(Path(cfg["_dir"]) / Path(a.config).name), size=a.size, bleed=a.bleed,
                     flip_inside=a.innen_drehen, dummy=a.platzhalter)

    out_root.mkdir(parents=True, exist_ok=True)
    print(f"{len(rows)} recipients ({a.format}) -> {out_root}", flush=True)
    failed: list[str] = []
    with ProcessPoolExecutor(max_workers=a.jobs) as ex:
        futs = {
            ex.submit(render_one, r, str(out_root), a.radius, a.year, a.force, a.format, a.country, klapp): r
            for r in rows
        }
        for fut in as_completed(futs):
            r = futs[fut]
            try:
                print(fut.result(), flush=True)
            except Exception:
                failed.append(f"{r['vorname']} {r['nachname']}")
                print(f"FAIL  {r['vorname']} {r['nachname']}\n{traceback.format_exc()}", flush=True)
    overview(out_root, card_format=a.format)
    print(f"finished; failed: {failed or 'none'}", flush=True)
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
