#!/usr/bin/env python
"""Draw the example images for the family photo card: a snowman family instead of real people.

    .venv-pm/bin/python examples/klappkarte/bilder_erzeugen.py

Writes titelbild.jpg, collage.jpg and unterschrift1..4.png next to this file.
"""
import io
import sys
from pathlib import Path

import numpy as np
from matplotlib.patches import Circle, Ellipse, Polygon, Rectangle
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

import weihnachtskarte as wk  # noqa: E402
import xmas_card as base  # noqa: E402

DAY = ("#CFE6EE", "#8FBFD3")
DUSK = ("#F3C9A5", "#8B7FA8")
NIGHT = (wk.TEAL_LIGHT, "#12302A")
ROOM = ("#F2D9A8", "#C98B5A")
NAMES = ("Anna", "Beat", "Carla", "Dora")


def to_image(fig) -> Image.Image:
    buf = io.BytesIO()
    fig.savefig(buf, dpi=wk.DPI, format="png")
    return Image.open(buf).convert("RGB")


def scene(w, h, sky, ground=0.28, snow=True, seed=1):
    """Empty landscape; returns figure, axes and the height of the ground in mm."""
    fig, bg = wk.new_card(w, h)
    wk.textured_bg(bg, w, h, *sky, center=(0.5, 0.45), grain=0.02, seed=seed)
    ax = wk.layer(fig, w, h, 5)
    g = ground * h
    if snow:
        wk.snow_hills(ax, w, [(g * 1.12, [(h * 0.03, w * 0.17, seed)], wk.SNOW_SHADE, 0),
                              (g * 0.92, [(h * 0.02, w * 0.21, seed + 2)], wk.SNOW, 1)], z=2)
        rng = np.random.default_rng(seed)
        n = int(w * h / 12)
        ax.scatter(rng.uniform(0, w, n), rng.uniform(g, h, n), s=rng.uniform(0.3, 3, n), c="white",
                   alpha=0.8, linewidths=0, zorder=3)
    return fig, ax, g


def cover_image() -> Image.Image:
    w, h = 186.0, 135.0  # 7x5" card plus 4 mm bleed
    fig, ax, _ = scene(w, h, NIGHT, ground=0.30, seed=4)
    rng = np.random.default_rng(8)
    for _ in range(26):
        x, y = rng.uniform(5, w - 5), rng.uniform(72, h - 4)
        wk.snowflake(ax, x, y, rng.uniform(1.5, 4), rot=rng.uniform(0, 60), alpha=0.7, z=4)
    wk.xmas_tree(ax, w / 2, 36, 86, tiers=5, z=10)
    for x, hh, c in [(14, 44, wk.PINE2), (34, 30, wk.PINE3), (172, 48, wk.PINE2), (151, 32, wk.PINE3)]:
        wk.xmas_tree(ax, x, 37, hh, color=c, star=False, ornaments=False, z=8)
    for x, y, s in [(48, 30, 36), (78, 28, 32), (110, 28, 27), (138, 30, 24)]:  # the "family"
        wk.snowman(ax, x, y, s, z=30)
    wk.snow_hills(ax, w, [(21, [(1.6, 30, 1.0)], wk.TEAL_DARK, 0)], z=40)  # calm area for the title
    return to_image(fig)


def tile(n: int, w: float, h: float) -> Image.Image:
    """One of the 13 collage pictures."""
    if n == 1:  # village
        fig, ax, g = scene(w, h, DUSK, seed=n)
        wk.house(ax, w * 0.12, g * 0.8, w * 0.24, h * 0.22, wall=wk.RUST)
        wk.church(ax, w * 0.52, g * 0.8, w * 0.27)
    elif n == 2:  # mountains
        fig, ax, g = scene(w, h, DAY, seed=n)
        wk.mountains(ax, w * 0.48, g, w * 0.62, z=1)
        wk.xmas_tree(ax, w * 0.86, g * 0.6, h * 0.45, star=False, ornaments=False)
    elif n == 3:  # deer
        fig, ax, g = scene(w, h, DUSK, seed=n)
        wk.xmas_tree(ax, w * 0.2, g * 0.7, h * 0.6, color=wk.PINE2, star=False, ornaments=False)
        wk.deer(ax, w * 0.6, g * 0.6, h * 0.36)
    elif n == 4:  # two friends
        fig, ax, g = scene(w, h, DAY, seed=n)
        wk.snowman(ax, w * 0.34, g * 0.35, h * 0.48)
        wk.snowman(ax, w * 0.66, g * 0.35, h * 0.40)
    elif n == 5:  # sailing
        fig, ax, g = scene(w, h, DAY, snow=False, seed=n)
        ax.add_patch(Rectangle((0, 0), w, h * 0.38, fc="#4F93A8", ec="none"))
        ax.add_patch(Circle((w * 0.8, h * 0.8), h * 0.09, fc=wk.GOLD_LIGHT, ec="none"))
        x = w * 0.45
        ax.add_patch(Polygon([(x - 9, h * 0.38), (x + 9, h * 0.38), (x + 6, h * 0.28), (x - 6, h * 0.28)], fc=wk.BRICK))
        ax.add_patch(Polygon([(x, h * 0.42), (x, h * 0.86), (x + 8, h * 0.42)], fc=wk.SNOW))
        ax.add_patch(Polygon([(x - 1, h * 0.42), (x - 1, h * 0.76), (x - 7, h * 0.42)], fc=wk.APRICOT))
    elif n == 6:  # big centre picture: everybody
        fig, ax, g = scene(w, h, DAY, seed=n)
        wk.mountains(ax, w * 0.5, g, w * 0.62, z=1)
        for x, s in [(0.18, 0.54), (0.41, 0.48), (0.63, 0.41), (0.83, 0.36)]:
            wk.snowman(ax, w * x, g * 0.3, h * s)
    elif n == 7:  # presents
        fig, ax, g = scene(w, h, ROOM, snow=False, seed=n)
        ax.add_patch(Rectangle((0, 0), w, h * 0.25, fc=wk.BARK, ec="none"))
        wk.gift(ax, w * 0.14, h * 0.18, w * 0.34, h * 0.34)
        wk.gift(ax, w * 0.54, h * 0.18, w * 0.28, h * 0.24, box=wk.TEAL, ribbon=wk.GOLD_LIGHT)
        wk.gift(ax, w * 0.2, h * 0.56, w * 0.22, h * 0.18, box=wk.SAGE_DARK, ribbon=wk.RUST)
    elif n == 8:  # pizza
        fig, ax, g = scene(w, h, ROOM, snow=False, seed=n)
        c, r = (w / 2, h / 2), min(w, h) * 0.38
        for k, col in [(1.18, wk.SNOW), (1.0, wk.TAN), (0.88, wk.RUST), (0.82, "#F1CF7A")]:
            ax.add_patch(Circle(c, r * k, fc=col, ec="none"))
        for a in np.linspace(0, 2 * np.pi, 8)[:-1]:
            p = (c[0] + r * 0.5 * np.cos(a), c[1] + r * 0.5 * np.sin(a))
            ax.add_patch(Circle(p, r * 0.13, fc=wk.RUST, ec="none"))
            q = (c[0] + r * 0.28 * np.cos(a + 0.5), c[1] + r * 0.28 * np.sin(a + 0.5))
            ax.add_patch(Ellipse(q, r * 0.2, r * 0.09, angle=np.degrees(a), fc=wk.PINE, ec="none"))
    elif n == 9:  # hot chocolate
        fig, ax, g = scene(w, h, DUSK, snow=False, seed=n)
        ax.add_patch(Rectangle((0, 0), w, h * 0.22, fc=wk.BARK, ec="none"))
        x, y, cw, ch = w * 0.27, h * 0.16, w * 0.40, h * 0.38
        ax.add_patch(Ellipse((x + cw, y + ch * 0.55), cw * 0.5, ch * 0.55, fc="none", ec=wk.RUST, lw=5))
        ax.add_patch(Rectangle((x, y), cw, ch, fc=wk.RUST, ec="none"))
        ax.add_patch(Ellipse((x + cw / 2, y + ch), cw, ch * 0.24, fc="#5A2E1A", ec=wk.RUST, lw=2))
        for dx in (0.35, 0.6):
            ax.add_patch(Circle((x + cw * dx, y + ch), cw * 0.08, fc=wk.SNOW, ec="none", zorder=5))
            t = np.linspace(0, 1, 40)
            ax.plot(x + cw * dx + 1.1 * np.sin(t * 9), y + ch * (1.25 + 0.7 * t), color=wk.SNOW, lw=2, alpha=0.7)
        wk.snowflake(ax, x + cw / 2, y + ch * 0.42, cw * 0.24, color=wk.SNOW, lw=1)
    elif n == 10:  # snowman at night
        fig, ax, g = scene(w, h, NIGHT, seed=n)
        wk.snowman(ax, w * 0.3, g * 0.5, h * 0.44)
        wk.xmas_tree(ax, w * 0.7, g * 0.6, h * 0.72)
    elif n == 11:  # forest
        fig, ax, g = scene(w, h, DAY, seed=n)
        for x, s, c in [(0.15, 0.6, wk.PINE2), (0.38, 0.75, wk.PINE), (0.62, 0.62, wk.PINE3), (0.85, 0.72, wk.PINE2)]:
            wk.xmas_tree(ax, w * x, g * 0.6, h * s, color=c, star=False, ornaments=False)
    elif n == 12:  # cottage
        fig, ax, g = scene(w, h, NIGHT, seed=n)
        wk.house(ax, w * 0.28, g * 0.7, w * 0.36, h * 0.30, wall=wk.APRICOT)
        wk.xmas_tree(ax, w * 0.82, g * 0.6, h * 0.55)
    else:  # deer pair
        fig, ax, g = scene(w, h, DUSK, seed=n)
        wk.deer(ax, w * 0.3, g * 0.6, h * 0.32)
        wk.deer(ax, w * 0.72, g * 0.6, h * 0.26, facing=-1)
    return to_image(fig)


def collage_image() -> Image.Image:
    W, H, gap = 2102, 1500, 5
    x = (0.0, 0.2446, 0.5073, 0.7712, 1.0)
    y = (0.0, 0.236, 0.499, 0.813, 1.0)
    yb = 0.760  # lower edge of the big centre picture
    slots = [(x[0], y[0], x[1], y[1]), (x[1], y[0], x[2], y[1]), (x[2], y[0], x[3], y[1]), (x[3], y[0], x[4], y[1]),
             (x[0], y[1], x[1], y[2]), (x[1], y[1], x[3], yb), (x[3], y[1], x[4], y[2]),
             (x[0], y[2], x[1], y[3]), (x[3], y[2], x[4], y[3]),
             (x[0], y[3], x[1], y[4]), (x[1], yb, x[2], y[4]), (x[2], yb, x[3], y[4]), (x[3], y[3], x[4], y[4])]
    out = Image.new("RGB", (W, H), "white")
    for n, (x0, y0, x1, y1) in enumerate(slots, start=1):
        left, top = round(x0 * W) + (gap if x0 else 0), round(y0 * H) + (gap if y0 else 0)
        w, h = round(x1 * W) - left, round(y1 * H) - top
        out.paste(tile(n, w / wk.DPI * 25.4, h / wk.DPI * 25.4).resize((w, h)), (left, top))
    return out


def signature_image(name: str) -> Image.Image:
    im = Image.new("RGB", (1200, 600), "white")
    font = ImageFont.truetype(str(ROOT / "fonts/GreatVibes-Regular.ttf"), 300)
    ImageDraw.Draw(im).text((600, 300), name, font=font, fill="#1B2352", anchor="mm")
    return im.rotate(4, fillcolor="white", resample=Image.BICUBIC)


if __name__ == "__main__":
    base.load_fonts()
    cover_image().save(HERE / "titelbild.jpg", quality=88, dpi=(wk.DPI, wk.DPI))
    collage_image().save(HERE / "collage.jpg", quality=88, dpi=(wk.DPI, wk.DPI))
    for i, name in enumerate(NAMES, start=1):
        signature_image(name).save(HERE / f"unterschrift{i}.png", optimize=True)
    print(f"Done: {HERE}")
