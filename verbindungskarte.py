"""One map with the sender's and the recipient's home, joined by the shortest way.

Everything is drawn in the Equal Earth projection, centred on the longitude halfway
between the two homes. The scale follows from their distance:

    neighbours   OpenStreetMap: streets, forests, water (buildings if very close)
    otherwise    Natural Earth: countries, lakes, rivers, larger cities

Natural Earth (public domain) is downloaded once into cache/naturalearth/.
"""
from __future__ import annotations

import io
import math
import os
import tempfile
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
NE_DIR = HERE / "cache" / "naturalearth"
NE_URL = "https://naciscdn.org/naturalearth"

INK = "#3A3330"
WATER, SHORE = "#B9D6DA", "#7FAAB3"
PAPER = "#F7F1E3"
COUNTRIES = ["#F0E3C0", "#D5DFC0", "#EFD0BE", "#E9D29A", "#C3D3BC", "#F3E7D3", "#E4C3AE"]

MIN_WIDTH = 1_300  # metres shown from edge to edge if both live next door
STREETS_BELOW = 45_000  # narrower maps use OpenStreetMap ...
BUILDINGS_BELOW = 4_000
NE_MIN_WIDTH = 120_000  # ... wider ones Natural Earth, which is too coarse below this
TOWNS_BELOW = 500_000  # built-up areas and main roads
WORLD_ABOVE = 2_500_000  # wider than this: generalised shapes, no rivers


def equal_earth(lon_0: float) -> str:
    return f"+proj=eqearth +lon_0={lon_0:.6f} +datum=WGS84 +units=m +no_defs"


def wrap_lon(lon, lon_0: float):
    """Longitude shifted by full turns into lon_0 +/- 180."""
    return (np.asarray(lon) - lon_0 + 180) % 360 - 180 + lon_0


def middle_lon(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Longitude halfway between two (lat, lon) points, the short way round."""
    return float(wrap_lon(a[1] + ((b[1] - a[1] + 180) % 360 - 180) / 2, 0))


def distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    from pyproj import Geod

    return Geod(ellps="WGS84").inv(a[1], a[0], b[1], b[0])[2] / 1000


def format_km(km: float) -> str:
    return "unter 1" if km < 1 else f"{km:,.0f}".replace(",", "\u202f" if km >= 10_000 else "")


def great_circle(a: tuple[float, float], b: tuple[float, float], n: int = 200) -> np.ndarray:
    """(lon, lat) points of the shortest way from a to b."""
    from pyproj import Geod

    if distance_km(a, b) < 0.001:
        return np.array([(a[1], a[0]), (b[1], b[0])])
    between = Geod(ellps="WGS84").npts(a[1], a[0], b[1], b[0], n)
    return np.array([(a[1], a[0]), *between, (b[1], b[0])])


@dataclass(frozen=True)
class View:
    """Map section: projection plus the position of the image in it."""

    crs: str
    lon_0: float
    x0: float  # left edge in projected metres
    y1: float  # upper edge
    scale: float  # metres per pixel
    w: int
    h: int

    @property
    def width(self) -> float:
        return self.w * self.scale

    @property
    def bounds(self) -> tuple[float, float, float, float]:
        return self.x0, self.y1 - self.h * self.scale, self.x0 + self.width, self.y1

    @property
    def streets(self) -> bool:
        return self.width < STREETS_BELOW

    def project(self, lon, lat):
        from pyproj import Transformer

        return Transformer.from_crs("EPSG:4326", self.crs, always_xy=True).transform(lon, lat)

    def pixel(self, lon, lat):
        x, y = self.project(lon, lat)
        return (np.asarray(x) - self.x0) / self.scale, (self.y1 - np.asarray(y)) / self.scale


def fit_view(home, there, w: int, h: int, safe: tuple[float, float, float, float]) -> View:
    """Largest scale at which both homes and the way between them fit into `safe` (px: l, t, r, b)."""
    from pyproj import Transformer

    lon_0 = middle_lon(home, there)
    crs = equal_earth(lon_0)
    tf = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    x, y = tf.transform(*great_circle(home, there).T)
    dx, dy = np.ptp(x), np.ptp(y)
    left, top, right, bottom = safe
    scale = max(dx / (right - left), dy / (bottom - top), MIN_WIDTH / w)
    if scale * w >= STREETS_BELOW:
        scale = max(scale, NE_MIN_WIDTH / w)
    x0 = (x.min() + x.max()) / 2 - (left + right) / 2 * scale
    y1 = (y.min() + y.max()) / 2 + (top + bottom) / 2 * scale
    pole = tf.transform(lon_0, 90)[1]
    if h * scale < 2 * pole:  # do not show empty space beyond the poles if it can be avoided
        y1 = min(max(y1, h * scale - pole), pole)
    return View(crs, lon_0, x0, y1, scale, w, h)


# ---------------------------------------------------------------------------
# Natural Earth
# ---------------------------------------------------------------------------
def natural_earth_file(name: str) -> Path:
    """`10m/physical/ne_10m_lakes` -> local zip, downloaded on first use."""
    import requests

    path = NE_DIR / f"{name.rsplit('/', 1)[1]}.zip"
    if not path.exists():
        NE_DIR.mkdir(parents=True, exist_ok=True)
        r = requests.get(f"{NE_URL}/{name}.zip", timeout=120)
        r.raise_for_status()
        fd, tmp = tempfile.mkstemp(dir=NE_DIR, suffix=".part")  # several cards render in parallel
        with os.fdopen(fd, "wb") as f:
            f.write(r.content)
        os.replace(tmp, path)
    return path


@cache
def natural_earth(name: str):
    import geopandas as gp

    gdf = gp.read_file(natural_earth_file(name))
    gdf.columns = [c if c == "geometry" else c.upper() for c in gdf.columns]
    return gdf


def in_view(gdf, view: View):
    """Reproject to the view; shapes are cut at the edge of the map, opposite its centre."""
    import geopandas as gp
    import pandas as pd
    import shapely

    half = min(180.0, 1.2 * math.degrees(view.width / 6.371e6) + 5) if view.width < 4e6 else 180.0
    parts = []
    for turn in (-360, 0, 360):
        window = shapely.box(view.lon_0 - half - turn, -90, view.lon_0 + half - turn, 90)
        hit = gdf[gdf.intersects(window)]
        if len(hit):
            cut = shapely.intersection(shapely.make_valid(hit.geometry.values), window)
            cut = shapely.segmentize(shapely.transform(cut, lambda c, t=turn: c + [t, 0]), 0.5)
            parts.append(hit.set_geometry(gp.GeoSeries(cut, index=hit.index, crs=4326)))
    if not parts:
        return gdf.iloc[:0].to_crs(view.crs)
    out = pd.concat(parts)
    # own longitudes stay unwrapped, so subtract lon_0 and use a projection centred on 0
    out.geometry = shapely.transform(out.geometry.values, lambda c: c - [view.lon_0, 0])
    tf_crs = equal_earth(0)
    out = out.to_crs(tf_crs).set_crs(view.crs, allow_override=True)
    return out[out.intersects(shapely.box(*view.bounds))]


def draw_countries(ax, view: View) -> None:
    res = "50m" if view.width > WORLD_ABOVE else "10m"
    land = in_view(natural_earth(f"{res}/cultural/ne_{res}_admin_0_countries"), view)
    land.plot(ax=ax, color=[COUNTRIES[int(c) % 7] for c in land["MAPCOLOR7"]], ec="none", zorder=1)
    land.boundary.plot(ax=ax, color=SHORE if res == "50m" else INK, lw=0.4 if res == "50m" else 0.9, zorder=4)
    lakes = [f"{res}/physical/ne_{res}_lakes"]
    if res == "10m":
        lakes.append("10m/physical/ne_10m_lakes_europe")
        for name in ("10m/physical/ne_10m_rivers_lake_centerlines", "10m/physical/ne_10m_rivers_europe"):
            rivers = in_view(natural_earth(name), view)
            if len(rivers):
                rivers.plot(ax=ax, color=SHORE, lw=1.0 if view.width < 6e5 else 0.6, zorder=2)
    if view.width < TOWNS_BELOW:
        for name, opts in [("10m/cultural/ne_10m_urban_areas", dict(fc="#CF8F7D", ec="none", zorder=1.5)),
                           ("10m/cultural/ne_10m_roads", dict(color="#A08D80", lw=0.9, zorder=2.5))]:
            shapes = in_view(natural_earth(name), view)
            if len(shapes):
                shapes.plot(ax=ax, **opts)
    for name in lakes:
        shapes = in_view(natural_earth(name), view)
        if len(shapes):
            shapes.plot(ax=ax, fc=WATER, ec=SHORE, lw=0.4, zorder=3)


def cities(view: View) -> list[tuple[float, float, str]]:
    """Larger cities in the view as (x px, y px, German name), most important first."""
    gdf = natural_earth("10m/cultural/ne_10m_populated_places")
    x, y = view.pixel(gdf.geometry.x.values, gdf.geometry.y.values)
    ok = (x > 0) & (x < view.w) & (y > 0) & (y < view.h)
    near = gdf[ok].assign(px=x[ok], py=y[ok]).sort_values(["SCALERANK", "POP_MAX"], ascending=[True, False])
    return [(r.px, r.py, r.NAME_DE or r.NAME) for r in near.itertuples()]


# ---------------------------------------------------------------------------
# OpenStreetMap
# ---------------------------------------------------------------------------
ROADS_MM = {"motorway": 1.0, "trunk": 0.9, "primary": 0.75, "secondary": 0.55, "tertiary": 0.45,
            "unclassified": 0.35, "residential": 0.35, "living_street": 0.35, "pedestrian": 0.35}


def fetch_osm(bbox: tuple[float, float, float, float], tags: dict):
    import time

    import osmnx as ox
    import requests

    for wait in (30, 90, None):
        try:
            return ox.features.features_from_bbox(bbox, tags)
        except requests.exceptions.ConnectionError:  # refused after too many requests
            if wait is None:
                raise
            time.sleep(wait)


def draw_streets(ax, view: View, red: str) -> None:
    import shapely
    from pyproj import Transformer

    back = Transformer.from_crs(view.crs, "EPSG:4326", always_xy=True)
    x0, y0, x1, y1 = view.bounds
    lon, lat = back.transform([x0, x1, x0, x1], [y0, y0, y1, y1])
    bbox = (min(lon), min(lat), max(lon), max(lat))
    window = shapely.box(*view.bounds).buffer(20 * view.scale)

    roads = [k for k in ROADS_MM if view.width < 9_000 or ROADS_MM[k] >= (0.45 if view.width < 20_000 else 0.55)]
    town = {"landuse": ["residential", "commercial", "industrial", "retail"]}
    green = {"landuse": ["forest", "meadow", "grass"], "natural": ["wood"], "leisure": ["park"]}
    wanted = {"landuse": town["landuse"] + green["landuse"], "natural": ["wood", "water"], "leisure": ["park"],
              "waterway": ["river"], "highway": roads}
    if view.width < BUILDINGS_BELOW:
        wanted["building"] = True
    data = fetch_osm(bbox, wanted)  # a single request per map, the server blocks eager clients
    data = data.to_crs(view.crs)
    data = data.set_geometry(shapely.intersection(shapely.make_valid(data.geometry.values), window))
    data = data[~data.is_empty]

    def layer(tags: dict, *types: str):
        hit = np.zeros(len(data), bool)
        for key, values in tags.items():
            if key in data:
                hit |= (data[key].notna() if values is True else data[key].isin(values)).values
        return data[hit & data.geometry.type.isin(types).values]

    area, line = ("Polygon", "MultiPolygon"), ("LineString", "MultiLineString")
    for tags, fc, ec, z in [(town, "#EFD0BE", "none", 1), (green, "#D5DFC0", "none", 2),
                            ({"natural": ["water"]}, WATER, SHORE, 3)]:
        if len(gdf := layer(tags, *area)):
            gdf.plot(ax=ax, fc=fc, ec=ec, lw=0.4, zorder=z)
    if len(gdf := layer({"waterway": ["river"]}, *line)):
        gdf.plot(ax=ax, color=SHORE, lw=1.5, zorder=2.5)
    if len(gdf := layer({"highway": roads}, *line)):
        mm = gdf["highway"].map(ROADS_MM) * (1.6 if view.width < BUILDINGS_BELOW else 1.0)
        gdf.plot(ax=ax, color=INK, lw=mm * 72 / 25.4 * 0.8, zorder=5, capstyle="round")
    if view.width < BUILDINGS_BELOW and len(gdf := layer({"building": True}, *area)):
        palette = np.array([red, "#8E1013", "#D9A441", "#2E6650", "#CF5A4A", red])
        gdf.plot(ax=ax, color=np.random.default_rng(7).choice(palette, len(gdf)), ec=INK, lw=0.15, zorder=6)


# ---------------------------------------------------------------------------
# Labels
# ---------------------------------------------------------------------------
def overlaps(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def star(d: ImageDraw.ImageDraw, x: float, y: float, r: float, fill: str, line: str) -> None:
    pts = [(x + (r if i % 2 == 0 else 0.42 * r) * math.cos(math.radians(36 * i - 90)),
            y + (r if i % 2 == 0 else 0.42 * r) * math.sin(math.radians(36 * i - 90))) for i in range(10)]
    d.polygon(pts, fill=fill)
    d.line([*pts, pts[0], pts[1]], fill=line, width=max(1, round(r / 9)), joint="curve")


def render(home: tuple[float, float], there: tuple[float, float], home_label: str, there_label: str,
           size: tuple[int, int], trim: int, mm: float, red: str) -> Image.Image:
    """Map of `size` px. `trim` px are cut off left, right and at the top; `mm` is px per millimetre."""
    from matplotlib.figure import Figure

    w, h = size
    view = fit_view(home, there, w, h, (trim + 24 * mm, trim + 19 * mm, w - trim - 24 * mm, h - 19 * mm))
    fig = Figure(figsize=(w / 300, h / 300), dpi=300)
    fig.patch.set_facecolor(PAPER)
    ax = fig.add_axes([0, 0, 1, 1])
    if view.streets:
        draw_streets(ax, view, red)
    else:
        # outline of the globe, only visible on world maps
        lat = np.linspace(-90, 90, 181)
        edge = [view.project(np.full(181, view.lon_0 + s * 179.9999), lat) for s in (-1, 1)]
        ax.fill(np.r_[edge[0][0], edge[1][0][::-1]], np.r_[edge[0][1], edge[1][1][::-1]], fc=WATER, zorder=0)
        draw_countries(ax, view)
    x0, y0, x1, y1 = view.bounds
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("auto")
    ax.axis("off")
    buf = io.BytesIO()
    fig.savefig(buf, dpi=300, format="png")
    big = Image.open(buf).convert("RGB").resize(size)

    ends = [tuple(map(float, view.pixel(p[1], p[0]))) for p in (home, there)]
    font = ImageFont.truetype(str(HERE / "fonts" / "Lato-Black.ttf"), round(5.2 * mm))
    small = ImageFont.truetype(str(HERE / "fonts" / "Lato-Bold.ttf"), round(2.6 * mm))
    d = ImageDraw.Draw(big)

    # the northern home is labelled above its star and the southern below, so they never collide
    r = 4.2 * mm
    north = 0 if ends[0][1] <= ends[1][1] else 1
    labels, taken = [], []
    for i, ((x, y), text) in enumerate(zip(ends, (home_label, there_label))):
        half = font.getlength(text) / 2
        lx = min(max(x, trim + 5 * mm + half), w - trim - 5 * mm - half)
        pos, anchor = ((lx, y - r - 1.8 * mm), "ms") if i == north else ((lx, y + r + 1.4 * mm), "mt")
        labels.append((pos, anchor, text))
        taken += [d.textbbox(pos, text, font=font, anchor=anchor, stroke_width=round(mm)),
                  (x - 1.5 * r, y - 1.5 * r, x + 1.5 * r, y + 1.5 * r)]

    # the way between the homes: dashes of equal length on paper
    way = np.array(view.pixel(*great_circle(home, there).T)).T
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(way, axis=0).T))]
    dashes = []
    for a in np.arange(0, s[-1], 3.4 * mm):
        t = np.linspace(a, min(a + 2.0 * mm, s[-1]), 3)
        dashes.append(list(zip(np.interp(t, s, way[:, 0]), np.interp(t, s, way[:, 1]))))
    on_way = list(zip(np.interp(np.arange(0, s[-1], mm), s, way[:, 0]), np.interp(np.arange(0, s[-1], mm), s, way[:, 1])))

    if not view.streets:
        shown = 0
        for x, y, name in cities(view):
            box = (x - mm, y - 1.8 * mm, x + 2.4 * mm + small.getlength(name), y + 1.8 * mm)
            inside = box[0] > trim + 3 * mm and box[2] < w - trim - 3 * mm and box[1] > trim + 3 * mm and box[3] < h - 3 * mm
            blocked = any(overlaps(box, t) for t in taken) or any(
                box[0] - mm < px < box[2] + mm and box[1] - mm < py < box[3] + mm for px, py in on_way)
            if not inside or blocked:
                continue
            d.ellipse((x - 0.6 * mm, y - 0.6 * mm, x + 0.6 * mm, y + 0.6 * mm), fill=INK)
            d.text((x + 1.5 * mm, y), name, font=small, fill=INK, anchor="lm", stroke_width=round(0.35 * mm),
                   stroke_fill=PAPER)
            taken.append((box[0] - 5 * mm, box[1] - 3 * mm, box[2] + 5 * mm, box[3] + 3 * mm))
            shown += 1
            if shown == 14:
                break

    # drawn three times as large and scaled down, because PIL draws lines and shapes with hard edges
    f = 3
    top = Image.new("RGBA", (w * f, h * f), (255, 255, 255, 0))
    td = ImageDraw.Draw(top)
    td.line([(x * f, y * f) for x, y in way], fill="#FFFFFF", width=round(1.9 * mm * f), joint="curve")
    for dash in dashes:
        td.line([(x * f, y * f) for x, y in dash], fill=red, width=round(mm * f), joint="curve")
    for x, y in ends:
        td.ellipse([v * f for v in (x - 1.35 * r, y - 1.35 * r, x + 1.35 * r, y + 1.35 * r)], fill=(255, 255, 255, 190))
    star(td, ends[0][0] * f, ends[0][1] * f, r * f, red, "#FFFFFF")  # home of the senders
    star(td, ends[1][0] * f, ends[1][1] * f, r * f, "#F2C230", red)  # home of the recipient
    top = top.resize(size, Image.LANCZOS)
    big.paste(top, (0, 0), top)
    for pos, anchor, text in labels:
        d.text(pos, text, font=font, fill=INK, anchor=anchor, stroke_width=round(0.9 * mm), stroke_fill="#FFFFFF")
    return big
