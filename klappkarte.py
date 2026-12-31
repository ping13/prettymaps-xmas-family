#!/usr/bin/env python
"""Family photo Klappkarte: landscape card with a top fold and four printed panels.

    1 front    full-bleed title photo + "Weihnachten <year>"
    2 inside   finished collage image, upper half when opened
    3 inside   greeting text on red with a personal salutation, lower half when opened
    4 back     personal map with your home and the recipient's home (Equal Earth
               projection), or only the streets around the recipient's home

Input for panels 1-3 is a cover image, a collage image and the text, all named in
a TOML file (see klappkarte.example.toml). Panels 3 and 4 change per recipient.

    # layout with the drawn example images (snowman family) instead of your own
    .venv-pm/bin/python klappkarte.py --config klappkarte.example.toml --platzhalter

    # one real card; use batch_cards.py --format klappkarte for the whole list
    .venv-pm/bin/python klappkarte.py --name "Wilhelm Tell" --address "Bundesplatz 2, 3000 Bern, Schweiz"

Outputs (in --out, sRGB, 300 dpi):
    karte.pdf             2 pages, opened flat incl. bleed: outside (4 over 1), inside (2 over 3)
    aussen.jpg innen.jpg  the same two sheets as images
    prodigi.jpg           all four panels in one image, as in Prodigi's 7x5" landscape template (7x5 only)
    seite1..4.jpg         single upright panels at trim size, for checking
    vorschau.jpg          all four panels on one sheet
"""
from __future__ import annotations

import argparse
import io
import tomllib
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageStat

HERE = Path(__file__).resolve().parent
DPI = 300
MIN_PHOTO_DPI = 200
RED = "#B51518"
WHITE = "#FFFFFF"

# closed size in mm (width, height)
SIZES = {
    "7x5": (178.0, 127.0),  # Prodigi 7x5"
    "a5": (210.0, 148.0),
    "a6": (148.0, 105.0),
}

def px(mm: float) -> int:
    return round(mm / 25.4 * DPI)


@dataclass(frozen=True)
class Panel:
    """Pixel geometry of one panel including bleed on all four sides."""

    w_mm: float
    h_mm: float
    bleed_mm: float

    @property
    def w(self) -> int:
        return px(self.w_mm)

    @property
    def h(self) -> int:
        return px(self.h_mm)

    @property
    def b(self) -> int:
        return px(self.bleed_mm)

    @property
    def size(self) -> tuple[int, int]:
        return self.w + 2 * self.b, self.h + 2 * self.b

    def at(self, fx: float, fy: float) -> tuple[int, int]:
        """Fraction of the trimmed panel -> pixel position."""
        return self.b + round(fx * self.w), self.b + round(fy * self.h)

    def font(self, name: str, frac: float) -> ImageFont.FreeTypeFont:
        """Font whose size is a fraction of the panel height."""
        return ImageFont.truetype(str(HERE / "fonts" / name), round(frac * self.h))


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
def load_config(path: str | Path) -> dict:
    path = Path(path)
    if not path.exists() and not path.is_absolute():
        path = HERE / path
    if not path.exists():
        raise SystemExit(f"Config not found: {path} (copy klappkarte.example.toml to klappkarte.toml)")
    cfg = tomllib.loads(path.read_text(encoding="utf-8"))
    cfg["_dir"] = str(path.resolve().parent)
    return cfg


def years(cfg: dict) -> dict[str, int]:
    return {"jahr": cfg["jahr"], "folgejahr": cfg["jahr"] + 1}


def photo_entry(cfg: dict, key: str) -> dict:
    """`"file.jpg"` or `{datei = "file.jpg", fokus = [x, y]}` -> dict with absolute path."""
    entry = cfg.get("bilder", {}).get(key)
    if not entry:
        raise FileNotFoundError(f"[bilder] {key} is not set")
    entry = {"datei": entry} if isinstance(entry, str) else dict(entry)
    entry["pfad"] = Path(cfg["_dir"]) / entry["datei"]
    if not entry["pfad"].exists():
        raise FileNotFoundError(f"[bilder] {key}: file not found: {entry['pfad']}")
    return entry


def signature_paths(cfg: dict) -> list[Path]:
    """Optional `unterschriften`: one scan per person, or a single scan with all of them."""
    files = cfg.get("bilder", {}).get("unterschriften", [])
    return [Path(cfg["_dir"]) / f for f in ([files] if isinstance(files, str) else files)]


def check_photos(cfg: dict) -> list[str]:
    errors = [f"[bilder] unterschriften: file not found: {f}" for f in signature_paths(cfg) if not f.exists()]
    for key in ("titelbild", "collage"):
        try:
            photo_entry(cfg, key)
        except FileNotFoundError as e:
            errors.append(str(e))
    return errors


# ---------------------------------------------------------------------------
# Photos and text
# ---------------------------------------------------------------------------
def cover(entry: dict, w: int, h: int, label: str) -> Image.Image:
    """Scale and crop a photo so it fills w x h, keeping `fokus` as central as possible."""
    if entry["pfad"].suffix.lower() in (".heic", ".heif"):
        import pillow_heif

        pillow_heif.register_heif_opener()
    with Image.open(entry["pfad"]) as im:
        im = ImageOps.exif_transpose(im)
        icc = im.info.get("icc_profile")
        im = im.convert("RGB")
    if icc:  # iPhones save Display P3; the print files are sRGB
        from PIL import ImageCms

        im = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(icc)),
                                       ImageCms.createProfile("sRGB"), outputMode="RGB")
    scale = max(w / im.width, h / im.height)
    if DPI / scale < MIN_PHOTO_DPI:
        print(f"WARNING: photo {label} ({entry['datei']}) prints at only {DPI / scale:.0f} dpi", flush=True)
    cw, ch = w / scale, h / scale
    lost = max(1 - cw / im.width, 1 - ch / im.height)
    if label == "collage" and lost > 0.02:
        print(f"WARNING: collage has the wrong proportions, {lost:.0%} is cropped "
              f"(ideal: {w} x {h} px)", flush=True)
    fx, fy = entry.get("fokus", (0.5, 0.45))
    x0 = min(max(fx * im.width - cw / 2, 0), im.width - cw)
    y0 = min(max(fy * im.height - ch / 2, 0), im.height - ch)
    return im.resize((w, h), Image.LANCZOS, box=(x0, y0, x0 + cw, y0 + ch))


def picture(cfg: dict, key: str, w: int, h: int, dummy: bool) -> Image.Image:
    """The configured image, or the drawn snowman family as a stand-in."""
    if dummy:
        file = f"{key}.jpg"
        return cover({"datei": file, "pfad": HERE / "examples" / "klappkarte" / file}, w, h, key)
    return cover(photo_entry(cfg, key), w, h, key)


def mirror_bleed(im: Image.Image, b: int) -> Image.Image:
    """Add b px on every side by mirroring the edge, so trimming removes nothing of the image."""
    w, h = im.size
    out = Image.new("RGB", (w + 2 * b, h + 2 * b))
    flip_x, flip_y = ImageOps.mirror(im), ImageOps.flip(im)
    both = ImageOps.mirror(flip_y)
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            tile = {(0, 0): im, (1, 0): flip_x, (0, 1): flip_y, (1, 1): both}[abs(dx), abs(dy)]
            out.paste(tile, (b + dx * w, b + dy * h))
    return out


def signature(path: Path) -> Image.Image:
    """Dark ink on light paper -> cropped alpha mask, tolerant of shadows in a phone photo."""
    import numpy as np
    from scipy.ndimage import gaussian_filter, label, maximum_filter

    if path.suffix.lower() in (".heic", ".heif"):
        import pillow_heif

        pillow_heif.register_heif_opener()
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGBA")
    im = Image.alpha_composite(Image.new("RGBA", im.size, WHITE), im).convert("L")
    im.thumbnail((2400, 2400), Image.LANCZOS)
    gray = np.asarray(im, float)
    k = max(im.size) // 25
    paper = gaussian_filter(maximum_filter(gray, size=k), k)  # local paper brightness
    alpha = np.clip((0.88 - gray / np.maximum(paper, 1)) / 0.30, 0, 1)
    parts, _ = label(alpha > 0.2, structure=np.ones((3, 3)))
    small = np.bincount(parts.ravel()) < 2e-5 * gray.size  # dust and paper grain
    small[0] = False
    alpha[small[parts]] = 0
    ys, xs = np.where((alpha > 0.2) & (parts > 0))
    if not len(ys):
        raise SystemExit(f"No ink found in signature {path}")
    mask = Image.fromarray((alpha * 255).astype("uint8"))
    return mask.crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))


def draw_signatures(im: Image.Image, cfg: dict, p: Panel, top: float) -> None:
    """Signatures side by side in white between the text and the printed names."""
    masks = [signature(f) for f in signature_paths(cfg)]
    if not masks:
        return
    x0, x1, bottom = 0.093, 0.930, 0.875
    top = max(top, bottom - 0.22)
    if bottom - top < 0.08:
        raise SystemExit("Greeting text is too long to leave room for the signatures")
    cell = (x1 - x0) * p.w / len(masks)
    for i, m in enumerate(masks):
        scale = min(0.86 * cell / m.width, (bottom - top) * p.h / m.height)
        m = m.resize((max(1, round(m.width * scale)), max(1, round(m.height * scale))), Image.LANCZOS)
        x = p.at(x0, 0)[0] + round(cell * (i + 0.5) - m.width / 2)
        y = round((p.at(0, top)[1] + p.at(0, bottom)[1] - m.height) / 2)
        im.paste(Image.new("RGB", m.size, WHITE), (x, y), m)


def wrap(text: str, font: ImageFont.FreeTypeFont, max_w: float) -> list[str]:
    """Keep explicit line breaks, wrap lines that are too long."""
    lines = []
    for raw in text.strip().split("\n"):
        line = ""
        for word in raw.split():
            trial = f"{line} {word}".strip()
            if line and font.getlength(trial) > max_w:
                lines.append(line)
                line = word
            else:
                line = trial
        lines.append(line)
    return lines


def fitted(p: Panel, name: str, frac: float, text: str, max_w: float) -> ImageFont.FreeTypeFont:
    """Largest font up to `frac` in which the text fits max_w."""
    font = p.font(name, frac)
    return p.font(name, frac * min(1.0, max_w / max(font.getlength(text), 1)))


# ---------------------------------------------------------------------------
# Panels (upright, with bleed)
# ---------------------------------------------------------------------------
def panel_front(cfg: dict, p: Panel, dummy: bool) -> Image.Image:
    im = picture(cfg, "titelbild", *p.size, dummy)
    title = cfg["texte"].get("titel", "").format(**years(cfg))
    if not title:  # e.g. already part of the image
        return im
    font, pos = fitted(p, "Lato-Black.ttf", 0.0855, title, 0.88 * p.w), p.at(0.5, 0.958)
    box = ImageDraw.Draw(im).textbbox(pos, title, font=font, anchor="ms")
    brightness = ImageStat.Stat(im.crop(box).convert("L")).mean[0]
    if brightness > 110:  # white text needs a soft shadow on snow, sky, ...
        shadow = Image.new("L", im.size, 0)
        ImageDraw.Draw(shadow).text(pos, title, font=font, fill=255, anchor="ms", stroke_width=px(0.8))
        shadow = shadow.filter(ImageFilter.GaussianBlur(px(1.3)))
        strength = min(1.0, (brightness - 110) / 90) * 0.85
        im.paste(Image.new("RGB", im.size, "#1C1512"), (0, 0), shadow.point(lambda v: round(v * strength)))
    ImageDraw.Draw(im).text(pos, title, font=font, fill=WHITE, anchor="ms")
    return im


def panel_collage(cfg: dict, p: Panel, dummy: bool) -> Image.Image:
    """The collage fills exactly the trimmed panel; the bleed is mirrored."""
    return mirror_bleed(picture(cfg, "collage", p.w, p.h, dummy), p.b)


def salutation(cfg: dict, person: dict) -> str:
    """`anrede` of the recipient ("Liebe Heidi"), or else the general one from the config."""
    general = cfg["texte"].get("anrede", "Hallo {vorname}")
    return (person.get("anrede") or "").strip() or general.format(**{**years(cfg), **person})


def panel_text(cfg: dict, p: Panel, person: dict) -> Image.Image:
    im = Image.new("RGB", p.size, cfg.get("farbe", RED))
    d = ImageDraw.Draw(im)
    fields = {**years(cfg), **person, "anrede": salutation(cfg, person)}
    t = {k: cfg["texte"][k].format(**fields) for k in ("ueberschrift", "text", "unterschrift")}

    heading = t["ueberschrift"].strip().split("\n")
    font = fitted(p, "Lato-Black.ttf", 0.0745, max(heading, key=len), 0.86 * p.w)
    for i, line in enumerate(heading):
        d.text(p.at(0.5, 0.140 + 0.0895 * i), line, font=font, fill=WHITE, anchor="ms")

    font = p.font("Lato-Bold.ttf", 0.0312)
    y, pitch, last = 0.373, 0.0372, 0.86
    lines = wrap(t["text"], font, 0.80 * p.w)
    if y + pitch * (len(lines) - 1) > last:
        raise SystemExit(f"Greeting text is too long: {len(lines)} lines, room for {int((last - y) / pitch) + 1}")
    for i, line in enumerate(lines):
        d.text(p.at(0.093, y + pitch * i), line, font=font, fill=WHITE, anchor="ls")

    draw_signatures(im, cfg, p, y + pitch * len(lines) + 0.01)
    d.text(p.at(0.930, 0.941), t["unterschrift"], fill=WHITE, anchor="rs",
           font=fitted(p, "Lato-Bold.ttf", 0.0365, t["unterschrift"], 0.80 * p.w))
    return im


def back_map_style():
    import weihnachtskarte as wk

    layers, style = wk.map_style()
    style["perimeter"]["fc"] = "#F7F1E3"
    style["farmland"].update(fc="#F0E6CE", ec="#E6D9BC")
    style["green"].update(fc="#D5DFC0", ec="#C6D2AE")
    style["water"].update(fc="#A9CCD3", ec="#7FAAB3")
    style["waterway"].update(fc="#A9CCD3", ec="#7FAAB3")
    style["streets"].update(fc="#3A3330", ec="#3A3330")
    style["building"].update(palette=[RED, "#8E1013", "#D9A441", "#2E6650", "#CF5A4A", RED], ec="#3A3330")
    return layers, style


MAPS = ("verbindung", "wohnort")


def map_kind(cfg: dict) -> str:
    """`[karte] art`: both homes on one map (default) or the streets around the recipient."""
    kind = cfg.get("karte", {}).get("art", MAPS[0])
    if kind not in MAPS:
        raise SystemExit(f"[karte] art must be one of {', '.join(MAPS)}, not {kind!r}")
    return kind


def home_address(cfg: dict) -> dict[str, str]:
    """Your home for the map: `[karte] zuhause` ("street, zip town, country") or else [absender]."""
    if text := cfg.get("karte", {}).get("zuhause", "").strip():
        parts = [s.strip() for s in text.split(",")]
        place = parts[1] if len(parts) > 1 else parts[0]
        town = " ".join(t for t in place.split() if not t.isdigit())
        return {"adresse": text, "strasse": parts[0], "ort": town}
    a = {k: str(v).strip() for k, v in cfg.get("absender", {}).items()}
    if not a.get("ort"):
        raise SystemExit("The map needs your home: fill in [absender] or [karte] zuhause in the config "
                         "(or set [karte] art = \"wohnort\" for the recipient's streets only)")
    place = f"{a.get('plz', '')} {a['ort']}".strip()
    if a.get("staat"):
        place = f"{a['ort']}, {a['staat']} {a.get('plz', '')}".strip()
    address = ", ".join(t for t in (a.get("strasse"), place, a.get("land") or "Schweiz") if t)
    return {"adresse": address, "strasse": a.get("strasse") or a["ort"], "ort": a["ort"]}


def panel_back(cfg: dict, p: Panel, person: dict, latlon: tuple[float, float], radius: float) -> Image.Image:
    return (panel_both if map_kind(cfg) == "verbindung" else panel_map)(cfg, p, person, latlon, radius)


def panel_both(cfg: dict, p: Panel, person: dict, latlon: tuple[float, float], radius: float) -> Image.Image:
    """Your home and the recipient's on one map; the scale follows from the distance, not from `radius`."""
    import osmnx as ox
    import verbindungskarte as vk

    red, home = cfg.get("farbe", RED), home_address(cfg)
    start = ox.geocode(home["adresse"])
    names = [home["ort"], person["ort"]]
    if names[0].casefold() == names[1].casefold():  # same town: tell them apart by street
        names = [home["strasse"], person["strasse"]]
    W, H = p.size
    band_top = p.at(0, 0.79)[1]
    im = Image.new("RGB", (W, H), red)
    # on an A6 card everything is drawn proportionally smaller
    im.paste(vk.render(start, latlon, *names, (W, band_top), p.b, p.w / SIZES["7x5"][0], red), (0, 0))
    extra = {"zuhause": names[0], "km": vk.format_km(vk.distance_km(start, latlon))}
    if "{zuhause}" in cfg["texte"].get("karte_zeile", ""):
        extra["ort"] = names[1]
    # both homes were located with OpenStreetMap, so the attribution stays on large scales too
    return caption(im, cfg, p, {**person, **extra}, "Karte: © OpenStreetMap-Mitwirkende, Natural Earth")


def panel_map(cfg: dict, p: Panel, person: dict, latlon: tuple[float, float], radius: float) -> Image.Image:
    """Full-bleed map with a star on the home and a red caption band.

    `radius` is the distance in metres from the home to the left/right edge.
    """
    import numpy as np
    import prettymaps
    import weihnachtskarte as wk
    import xmas_card as base
    from matplotlib.figure import Figure

    W, H = p.size
    band_top = p.at(0, 0.79)[1]
    fig = Figure(figsize=(W / DPI, H / DPI), dpi=DPI)
    ax = fig.add_axes([0, 0, 1, 1])
    layers, style = back_map_style()
    np.random.seed(7)  # building colours
    m_per_px = radius / (W / 2)
    prettymaps.plot(latlon, layers=layers, style=style, use_preset=False, circle=False, radius=radius * 1.03,
                    fig=fig, ax=ax, credit=False, show=False)
    mx, my = base.project_point(latlon)
    home_y = (p.b + band_top) / 2  # centre of the visible map
    ax.set_position([0, 0, 1, 1])
    ax.set_aspect("auto")
    ax.set_xlim(mx - radius, mx + radius)
    ax.set_ylim(my - (H - home_y) * m_per_px, my + home_y * m_per_px)
    ax.axis("off")
    fig.patch.set_facecolor(style["perimeter"]["fc"])

    mm = m_per_px * DPI / 25.4  # metres per printed mm
    for r, a in [(6.0, 0.30), (4.4, 0.55)]:
        ax.add_patch(wk.Circle((mx, my), r * mm, fc="white", ec="none", alpha=a, zorder=50))
    ax.add_patch(wk.Poly(base.star_path(mx, my, 4.2 * mm, 1.75 * mm), fc="#F2C230", ec=RED, lw=1.1,
                         joinstyle="miter", zorder=51))
    buf = io.BytesIO()
    fig.savefig(buf, dpi=DPI, format="png")
    im = Image.open(buf).convert("RGB").resize((W, H))
    return caption(im, cfg, p, {"zuhause": "", "km": "", **person}, "Karte: © OpenStreetMap-Mitwirkende")


def caption(im: Image.Image, cfg: dict, p: Panel, person: dict, credit: str) -> Image.Image:
    """Red band with greeting and one line of text below the map."""
    W, H = p.size
    band_top = p.at(0, 0.79)[1]
    d = ImageDraw.Draw(im)
    d.rectangle([0, band_top, W, H], fill=cfg.get("farbe", RED))
    d.rectangle([0, band_top - px(0.8), W, band_top], fill=WHITE)
    fields = {**years(cfg), **person}
    title = person.get("gruss") or cfg["texte"].get("karte_titel", "Frohe Weihnachten, {vorname}!").format(**fields)
    sub = cfg["texte"].get("karte_zeile", "{strasse} · {ort}").format(**fields)
    d.text(p.at(0.5, 0.885), title, font=fitted(p, "Lato-Black.ttf", 0.066, title, 0.86 * p.w), fill=WHITE, anchor="ms")
    d.text(p.at(0.5, 0.930), sub, font=fitted(p, "Lato-Bold.ttf", 0.0312, sub, 0.86 * p.w), fill=WHITE, anchor="ms")
    # the attribution is required by the OpenStreetMap licence
    d.text(p.at(0.5, 0.963), credit, font=p.font("Lato-Bold.ttf", 0.0165),
           fill="#F3C9C6", anchor="ms")
    return im


# ---------------------------------------------------------------------------
# Imposition and output
# ---------------------------------------------------------------------------
def sheet(top: Image.Image, bottom: Image.Image, p: Panel) -> Image.Image:
    """Join two panels at the fold; bleed remains on the outer edges only."""
    W, H = p.size
    out = Image.new("RGB", (W, 2 * (p.h + p.b)))
    out.paste(top.crop((0, 0, W, H - p.b)), (0, 0))
    out.paste(bottom.crop((0, p.b, W, H)), (0, p.b + p.h))
    return out


# Prodigi's template prodigi-greetings-card-landscape-7x5.psd: one 6117 x 2161 px image at 300 dpi with
# the outside sheet left and the inside sheet right, both turned 90 degrees counterclockwise.
PRODIGI_PX = (6117, 2161)
PRODIGI_BLEED = 34


def prodigi_artwork(outside: Image.Image, inside: Image.Image, p: Panel) -> Image.Image:
    W, H = PRODIGI_PX
    cut = p.b - PRODIGI_BLEED
    out = Image.new("RGB", PRODIGI_PX)
    x = 0
    for im, w in [(outside, W // 2), (inside, W - W // 2)]:
        im = im.crop((cut, cut, im.width - cut, im.height - cut)).rotate(90, expand=True)
        out.paste(im.resize((w, H), Image.LANCZOS), (x, 0))
        x += w
    return out


def render_inner(cfg: dict, p: Panel, person: dict, dummy: bool = False) -> list[Image.Image]:
    """Panels 1-3; only the text changes per recipient."""
    if not dummy and (errors := check_photos(cfg)):
        raise SystemExit("\n".join(["Images missing (use --platzhalter for a layout test):", *errors]))
    return [panel_front(cfg, p, dummy), panel_collage(cfg, p, dummy), panel_text(cfg, p, person)]


def save_card(inner: list[Image.Image], back: Image.Image, p: Panel, out: Path, flip_inside: bool = False) -> None:
    from PIL import ImageCms

    out.mkdir(parents=True, exist_ok=True)
    front, collage, text = inner
    icc = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    icc[24:36] = bytes(12)  # drop the creation time so that an unchanged card gives an identical file
    opts = dict(quality=95, subsampling=0, dpi=(DPI, DPI), icc_profile=bytes(icc))
    # With a top fold the back lies above the front and upside down on the flat sheet.
    outside = sheet(back.rotate(180), front, p)
    (out / "prodigi.jpg").unlink(missing_ok=True)  # never keep one from another size
    inside = sheet(collage, text, p)
    if (p.w_mm, p.h_mm) == SIZES["7x5"] and p.b >= PRODIGI_BLEED:
        prodigi_artwork(outside, inside, p).save(out / "prodigi.jpg", **opts)
    if flip_inside:
        inside = inside.rotate(180)
    outside.save(out / "aussen.jpg", **opts)
    inside.save(out / "innen.jpg", **opts)

    trimmed = [im.crop((p.b, p.b, p.b + p.w, p.b + p.h)) for im in (front, collage, text, back)]
    for i, im in enumerate(trimmed, start=1):
        im.save(out / f"seite{i}.jpg", **opts)
    w, h, gap = 1000, round(1000 * p.h / p.w), 40
    prev = Image.new("RGB", (2 * w + 3 * gap, 2 * h + 3 * gap), "#D9D3C5")
    for i, im in enumerate(trimmed):
        prev.paste(im.resize((w, h), Image.LANCZOS), (gap + (i % 2) * (w + gap), gap + (i // 2) * (h + gap)))
    prev.save(out / "vorschau.jpg", quality=92)
    # written last: batch_cards.py treats an existing karte.pdf as a finished card
    outside.save(out / "karte.pdf", save_all=True, append_images=[inside], resolution=DPI, quality=95, subsampling=0)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="klappkarte.toml")
    ap.add_argument("--name", default="Wilhelm Tell")
    ap.add_argument("--address", default="Bundesplatz 2, 3000 Bern, Schweiz")
    ap.add_argument("--anrede", help="salutation in the text, e.g. \"Lieber Wilhelm\"")
    ap.add_argument("--gruss", help="own headline on the map panel")
    ap.add_argument("--size", choices=sorted(SIZES), default="7x5", help="closed card size (default: 7x5 inch)")
    ap.add_argument("--bleed", type=float, default=4.0, help="bleed in mm (default 4)")
    ap.add_argument("--radius", type=float, default=650, help="metres from the home to the left/right map edge ([karte] art = \"wohnort\")")
    ap.add_argument("--innen-drehen", action="store_true", help="rotate the inside sheet by 180 degrees")
    ap.add_argument("--platzhalter", action="store_true", help="drawn example images instead of your own")
    ap.add_argument("--out", default="out_klappkarte")
    a = ap.parse_args()

    import osmnx as ox

    cfg = load_config(a.config)
    p = Panel(*SIZES[a.size], a.bleed)
    parts = [s.strip() for s in a.address.split(",")]
    place = parts[1] if len(parts) > 1 else ""
    person = {
        "name": a.name, "vorname": a.name.split()[0], "nachname": " ".join(a.name.split()[1:]),
        "strasse": parts[0], "ort": " ".join(t for t in place.split() if not t.isdigit()), "gruss": a.gruss, "anrede": a.anrede,
    }
    inner = render_inner(cfg, p, person, a.platzhalter)
    back = panel_back(cfg, p, person, ox.geocode(a.address), a.radius)
    out = HERE / a.out
    save_card(inner, back, p, out, a.innen_drehen)
    print(f"Done: {out}")


if __name__ == "__main__":
    main()
