#!/usr/bin/env python
"""Interactive 3D view of finished Klappkarten: one self-contained HTML file per card.

    .venv-pm/bin/python karte_3d.py out_klappkarte            # one card
    .venv-pm/bin/python karte_3d.py karten_2027 --index       # all cards in a folder + overview page

The four faces are cut out of the print file (prodigi.jpg, else aussen.jpg + innen.jpg) and mounted on
a folded sheet exactly as they lie there. A panel that would be printed upside down or on the wrong side
therefore also looks wrong here. The pages work offline and need no other files.
"""
from __future__ import annotations

import argparse
import base64
import html
import io
from pathlib import Path

from PIL import Image

from klappkarte import PRODIGI_BLEED

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "karte_3d.template.html"
PAGE = "karte_3d.html"
FACE_WIDTH = 1500  # px, sharp on a large screen at about 0.3 MB per face


def sheets(folder: Path) -> tuple[Image.Image, Image.Image]:
    """Flat outside and inside sheet, trimmed to the final size."""
    prodigi = folder / "prodigi.jpg"
    if prodigi.exists():
        art = Image.open(prodigi).convert("RGB")
        mid, b = art.width // 2, PRODIGI_BLEED
        flat = [art.crop(box).rotate(-90, expand=True)
                for box in ((0, 0, mid, art.height), (mid, 0, art.width, art.height))]
    else:
        flat = [Image.open(folder / f"{n}.jpg").convert("RGB") for n in ("aussen", "innen")]
        with Image.open(folder / "seite1.jpg") as panel:
            b = (flat[0].width - panel.width) // 2
    outside, inside = (im.crop((b, b, im.width - b, im.height - b)) for im in flat)
    return outside, inside


def faces(folder: Path) -> dict[str, Image.Image]:
    """Halves above and below the fold, in the orientation they have on the sheet."""
    out = {}
    for name, im in zip(("aussen", "innen"), sheets(folder)):
        half = im.height // 2
        out[f"{name}_oben"] = im.crop((0, 0, im.width, half))
        out[f"{name}_unten"] = im.crop((0, im.height - half, im.width, im.height))
    return out


def data_uri(im: Image.Image, width: int, quality: int = 86) -> str:
    im = im.resize((width, round(width * im.height / im.width)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def title(folder: Path) -> str:
    return "Klappkarte" if folder.name.startswith("out_") else folder.name.replace("_", " ")


def write_page(folder: Path) -> bool:
    """Write the page if it is missing or older than the card. Returns True if written."""
    page = folder / PAGE
    sources = [folder / "karte.pdf", TEMPLATE, Path(__file__)]
    if page.exists() and page.stat().st_mtime > max(s.stat().st_mtime for s in sources):
        return False
    parts = faces(folder)
    first = parts["aussen_unten"]
    text = TEMPLATE.read_text(encoding="utf-8")
    text = text.replace("{{titel}}", html.escape(title(folder)))
    text = text.replace("{{verhaeltnis}}", f"{first.height / first.width:.5f}")
    for name, im in parts.items():
        text = text.replace("{{%s}}" % name, data_uri(im, FACE_WIDTH))
    page.write_text(text, encoding="utf-8")
    return True


def write_index(root: Path, folders: list[Path]) -> Path:
    items = []
    for f in folders:
        with Image.open(f / "seite4.jpg") as im:
            thumb = data_uri(im.convert("RGB"), 480, 80)
        items.append(f'<a href="{html.escape(f.name)}/{PAGE}"><img src="{thumb}" alt="">{html.escape(title(f))}</a>')
    index = root / "karten_3d.html"
    index.write_text(f"""<!doctype html>
<html lang="de"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Karten in 3D</title>
<style>
body {{ margin: 0; padding: 32px; background: #d9d3c5; color: #2b2522; font: 16px/1.4 system-ui, sans-serif }}
h1 {{ font-size: 24px; margin: 0 0 24px }}
main {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(260px, 1fr)); gap: 24px }}
a {{ color: inherit; text-decoration: none }}
a:hover, a:focus-visible {{ text-decoration: underline }}
img {{ display: block; width: 100%; margin-bottom: 8px; box-shadow: 0 4px 14px #0003 }}
</style>
<h1>{len(folders)} Karten in 3D</h1>
<main>
{chr(10).join(items)}
</main></html>
""", encoding="utf-8")
    return index


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", type=Path, help="folder of one card, or of all cards with --index")
    ap.add_argument("--index", action="store_true", help="all cards in the folder, plus an overview page")
    a = ap.parse_args()

    folders = sorted(p.parent for p in a.folder.glob("*/karte.pdf")) if a.index else [a.folder]
    if not folders or not (folders[0] / "karte.pdf").exists():
        raise SystemExit(f"No finished cards in {a.folder}")
    written = sum(write_page(f) for f in folders)
    result = write_index(a.folder, folders) if a.index else a.folder / PAGE
    print(f"3D view: {result} ({written} new, {len(folders) - written} unchanged)")


if __name__ == "__main__":
    main()
