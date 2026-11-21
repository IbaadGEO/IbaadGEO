#!/usr/bin/env python3
"""Render the profile cards (cards/*.svg) and README.md from data/.

  python scripts/render_readme_cards.py           full render (needs requirements-build.txt)
  python scripts/render_readme_cards.py --daily   repo cards (+ activity cards) only; stdlib + Pillow
  python scripts/render_readme_cards.py --fonts   re-download and re-subset the two fonts
  STATIC=1 ...                                    every card at its final frame, no animation
"""
import base64, csv, io, json, math, os, random, re, sys
from datetime import date, datetime
from html import escape as hesc
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as esc

ROOT = Path(__file__).resolve().parent.parent
DATA, CARDS, FONTS = ROOT / "data", ROOT / "cards", ROOT / "data" / "fonts"
STATIC = os.environ.get("STATIC") == "1"

PAPER, INK, RED, TEAL, OCHRE, BROWN = "#F4EFE6", "#1F1B16", "#C8452D", "#2A8C82", "#D39B2A", "#8A6A4A"
MUTED, HAIR = "#6B5F52", "#C9BBA5"
COLOURS = {"red": RED, "teal": TEAL, "ochre": OCHRE, "brown": BROWN, "ink": INK}
LANG_COLOURS = {"Python": TEAL, "Jupyter Notebook": "#6FB3A9", "JavaScript": OCHRE, "TypeScript": "#B07E1F",
                "HTML": RED, "CSS": BROWN, "Shell": INK, "R": "#4B6A88", "MATLAB": "#9C4A2F"}
W = 860                      # full-width card
CONTENT = 846                # measured width of a GitHub profile README column
TD_PAD = 2 * 13 + 1          # GitHub table cell: 13px padding each side + 1px border
T_HERO, T_KEY, T_TILES, T_REPOS = 0.0, 1.6, 2.4, 3.2   # page plays top to bottom
DOT = " · "


# ---------------------------------------------------------------- text + fonts

FONT_SRC = {
    "fraunces": ("Fraunces", "https://raw.githubusercontent.com/undercasetype/Fraunces/master/fonts/ttf/Fraunces9pt-Regular.ttf"),
    "mono": ("JetBrains Mono", "https://raw.githubusercontent.com/JetBrains/JetBrainsMono/master/fonts/ttf/JetBrainsMono-Regular.ttf"),
}
UNICODES = list(range(0x20, 0x7F)) + list(range(0x2190, 0x2200)) + [0xB0, 0xB7]


def build_fonts():
    """Download both fonts, confirm they are the upright regular face, subset to WOFF2 + metrics."""
    import requests
    from fontTools import subset
    from fontTools.ttLib import TTFont
    FONTS.mkdir(parents=True, exist_ok=True)
    metrics = {}
    for key, (family, url) in FONT_SRC.items():
        f = TTFont(io.BytesIO(requests.get(url, timeout=60).content))
        style, os2 = f["name"].getDebugName(2), f["OS/2"]
        assert style == "Regular" and os2.usWeightClass == 400 and not os2.fsSelection & 1 and not f["head"].macStyle & 2, \
            f"{url} is not the upright regular face ({style}, weight {os2.usWeightClass})"
        opts = subset.Options()
        opts.flavor, opts.name_IDs = "woff2", [0, 1, 2, 3, 4, 5, 6, 13, 14]   # keep copyright + OFL licence
        opts.layout_features = ["kern"]       # no ligatures: smaller, and "->" stays two characters
        sub = subset.Subsetter(opts)
        sub.populate(unicodes=UNICODES)
        sub.subset(f)
        f.flavor = "woff2"
        f.save(FONTS / f"{key}.woff2")
        cmap, hmtx = f.getBestCmap(), f["hmtx"]
        metrics[key] = {"upm": f["head"].unitsPerEm, "adv": {chr(u): hmtx[g][0] for u, g in cmap.items()}}
        print(f"{key}: {family} {style}, weight {os2.usWeightClass}, {(FONTS / f'{key}.woff2').stat().st_size} B")
    (FONTS / "metrics.json").write_text(json.dumps(metrics, separators=(",", ":")))


_METRICS = None


def tw(s, font, size):
    """Rendered width of s in px, from the subset font's advance widths."""
    global _METRICS
    _METRICS = _METRICS or json.loads((FONTS / "metrics.json").read_text())
    m = _METRICS[font]
    return sum(m["adv"].get(c, m["upm"] * 0.55) for c in s) / m["upm"] * size


def wrap(s, font, size, width, max_lines=99):
    lines, cur = [], ""
    for word in s.split():
        if cur and tw(cur + " " + word, font, size) > width:
            lines.append(cur)
            cur = word
        else:
            cur = f"{cur} {word}".strip()
    lines.append(cur)
    if len(lines) > max_lines:
        last = " ".join(lines[max_lines - 1:])
        while tw(last + "...", font, size) > width:
            last = last[:-1].rstrip()
        lines = lines[:max_lines - 1] + [last + "..."]
    return lines


def font_faces(fonts):
    return "".join(
        f"@font-face{{font-family:'{FONT_SRC[k][0]}';src:url(data:font/woff2;base64,"
        f"{base64.b64encode((FONTS / f'{k}.woff2').read_bytes()).decode()}) format('woff2')}}" for k in fonts)


_TR = str.maketrans({"–": "-", "—": "-", "‘": "'", "’": "'", "“": '"', "”": '"',
                     "…": "...", "×": "x", "→": "->"})


def clean(v):
    """A profile value with any trailing TODO placeholder removed; None when nothing is left."""
    if v is None or isinstance(v, (list, dict, bool)):
        return None
    s = re.sub(r"(,\s*)?TODO.*$", "", str(v), flags=re.S).strip(" ,")
    return s.translate(_TR) or None


def n(v):
    s = f"{v:.1f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


# ---------------------------------------------------------------- svg scaffolding

KEYFRAMES = (
    "@keyframes draw{from{stroke-dasharray:1;stroke-dashoffset:1}to{stroke-dasharray:1;stroke-dashoffset:0}}"
    "@keyframes fade{from{opacity:0}to{opacity:1}}"
    "@keyframes rise{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}"
    "@keyframes slide{from{opacity:0;transform:translateX(-12px)}to{opacity:1;transform:none}}"
    "@keyframes pop{0%{transform:scale(0)}70%{transform:scale(1.35)}100%{transform:scale(1)}}"
    "@keyframes gx{from{transform:scaleX(0)}to{transform:scaleX(1)}}"
    "@keyframes gy{from{transform:scaleY(0)}to{transform:scaleY(1)}}"
    ".dr{animation:draw 1.4s ease-out both}.fd{animation:fade .6s ease-out both}"
    ".ri{animation:rise .7s cubic-bezier(.2,.7,.3,1) both}.sl{animation:slide .5s ease-out both}"
    ".po{animation:pop .35s ease-out both;transform-box:fill-box;transform-origin:center}"
    ".gx{animation:gx .9s cubic-bezier(.3,.7,.3,1) both;transform-box:fill-box;transform-origin:left}"
    ".gy{animation:gy .7s cubic-bezier(.3,.7,.3,1) both;transform-box:fill-box;transform-origin:bottom}"
)
REDUCED = "@media (prefers-reduced-motion:reduce){*{animation:none!important}.sm{visibility:hidden!important}.sf{visibility:visible!important}}"
BASE_CSS = ".f{font-family:'Fraunces',Georgia,serif}.m{font-family:'JetBrains Mono',Consolas,monospace}"


def d(t):
    """Inline animation delay (dropped in STATIC mode)."""
    return "" if STATIC else f' style="animation-delay:{t:.2f}s"'


def cls(c):
    return "" if STATIC else f' class="{c}"'


def svg(w, h, body, title, fonts=("fraunces", "mono"), css=""):
    style = font_faces(fonts) + BASE_CSS + css + ("" if STATIC else KEYFRAMES + REDUCED)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img">'
            f"<title>{esc(title)}</title><style>{style}</style>{body}</svg>")


def paper(w, h, rx=6):
    return f'<rect x=".5" y=".5" width="{w - 1}" height="{h - 1}" rx="{rx}" fill="{PAPER}" stroke="{HAIR}"/>'


def write(name, text):
    ET.fromstring(text)   # browsers refuse to draw malformed SVG in <img>; fail the build instead
    CARDS.mkdir(exist_ok=True)
    (CARDS / name).write_text(text, encoding="utf-8")


def count_up(x, y, figure, t0, attrs):
    """Headline figure that counts up from zero with SMIL <set> frames, then freezes."""
    m = re.match(r"(\d+)(.*)$", figure)
    if STATIC or not m:
        return f'<text x="{x}" y="{y}" {attrs}>{esc(figure)}</text>'
    target, suffix = int(m[1]), m[2]
    frames = sorted({round(target * i / 14) for i in range(15)})
    dt, out = 0.06, []
    for i, v in enumerate(frames[:-1]):
        out.append(f'<text x="{x}" y="{y}" {attrs} class="sm" visibility="hidden">{v}{esc(suffix)}'
                   f'<set attributeName="visibility" to="visible" begin="{t0 + i * dt:.2f}s" dur="{dt}s"/></text>')
    out.append(f'<text x="{x}" y="{y}" {attrs} class="sf" visibility="hidden">{esc(figure)}'
               f'<set attributeName="visibility" to="visible" begin="{t0 + (len(frames) - 1) * dt:.2f}s" fill="freeze"/></text>')
    return "".join(out)


# ---------------------------------------------------------------- hero

def terrain(p, nx, ny):
    """Elevation grid (m) and metres per grid cell: AWS Terrarium DEM if dem_center is set, else synthetic hills."""
    import numpy as np
    centre = p.get("dem_center")
    if isinstance(centre, list) and len(centre) == 2:
        try:
            import requests
            from PIL import Image
            from skimage.transform import resize
            lat, lon, zoom = centre[0], centre[1], 12
            tx = int((lon + 180) / 360 * 2 ** zoom)
            ty = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * 2 ** zoom)
            rows = []
            for dy in (-1, 0):                       # 4 x 2 tiles (1024 x 512 px) around the centre
                row = []
                for dx in (-2, -1, 0, 1):
                    url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{zoom}/{tx + dx}/{ty + dy}.png"
                    resp = requests.get(url, timeout=30)
                    resp.raise_for_status()
                    rgb = np.asarray(Image.open(io.BytesIO(resp.content)).convert("RGB"), float)
                    row.append(rgb[..., 0] * 256 + rgb[..., 1] + rgb[..., 2] / 256 - 32768)
                rows.append(np.hstack(row))
            z = np.vstack(rows)
            h_px = round(z.shape[1] * ny / nx)       # crop the middle band to the hero's aspect ratio
            assert h_px <= z.shape[0], "DEM block too short for the hero aspect ratio"
            top = (z.shape[0] - h_px) // 2
            z = resize(np.maximum(z[top:top + h_px], 0), (ny, nx), anti_aliasing=True)
            m_per_cell = 40075016 * math.cos(math.radians(lat)) / 2 ** zoom * 4 / nx
            return z, m_per_cell, clean(p.get("dem_place")) or f"{lat:.2f}, {lon:.2f}"
        except Exception as e:  # network or decode failure: fall back rather than fail the build
            print(f"DEM download failed ({e}); using synthetic terrain", file=sys.stderr)
    rng = np.random.default_rng(11)
    yy, xx = np.mgrid[0:ny, 0:nx]
    z = np.zeros((ny, nx))
    for _ in range(16):
        cx, cy = rng.uniform(-0.1, 1.1) * nx, rng.uniform(-0.2, 1.2) * ny
        sx, sy, a = rng.uniform(nx * .05, nx * .2), rng.uniform(ny * .12, ny * .5), rng.uniform(.4, 1)
        z += a * np.exp(-(((xx - cx) / sx) ** 2 + ((yy - cy) / sy) ** 2) / 2)
    z = 60 + (z - z.min()) / (z.max() - z.min()) * 560
    return z, 40.0, None


def hero(p):
    import numpy as np
    from skimage.measure import approximate_polygon, find_contours
    H, F = 300, 9                      # height, neatline inset
    nx, ny = 216, 76
    z, m_cell, place = terrain(p, nx, ny)
    sx, sy = W / (nx - 1), H / (ny - 1)
    lo, hi = float(z.min()), float(z.max())
    interval = next(i for i in (5, 10, 20, 25, 50, 100, 200, 500) if (hi - lo) / i <= 32)
    levels = np.arange(math.ceil(lo / interval) * interval, hi, interval)

    # name panel
    name, tag = esc(clean(p["name"]) or ""), clean(p.get("tagline")) or ""
    tag_lines = [line for sentence in re.split(r"(?<=\.)\s+", tag) for line in wrap(sentence, "fraunces", 15.5, 380)]
    pw = max(tw(p["name"], "fraunces", 50), max(tw(t, "fraunces", 15.5) for t in tag_lines)) + 58
    ph = 50 + 18 + 22 * len(tag_lines) + 26
    px, py = 46, (H - ph) / 2
    avoid = [(px - 10, py - 10, px + pw + 10, py + ph + 10), (W - 80, 0, W, 86), (W - 200, H - 52, W, H),
             (0, H - 40, 330, H)]

    def free(x, y):
        return F + 14 < x < W - F - 14 and F + 12 < y < H - F - 12 and \
            not any(a <= x <= c and b <= y <= e for a, b, c, e in avoid)

    paths, labels, placed = [], [], []
    for k, lev in enumerate(levels):
        coast = lev <= 0                 # DEM sea is clamped to 0: draw the shoreline, not a "0" contour
        index = round(lev / interval) % 5 == 0 and not coast
        segs = []
        for c in find_contours(z, 0.5 if coast else lev):
            pts = approximate_polygon(np.c_[c[:, 1] * sx, c[:, 0] * sy], tolerance=0.6)
            if len(pts) < 3:
                continue
            segs.append(f'<path d="M{" ".join(f"{n(x)} {n(y)}" for x, y in pts)}" pathLength="1"/>')
            if index:   # one rotated label per index contour, clear of the panel, corners and other labels
                seg_len = np.hypot(*np.diff(pts, axis=0).T)
                if seg_len.sum() < 110:
                    continue
                cum = np.cumsum(seg_len)
                for frac in (.5, .3, .7, .15, .85):
                    i = int(np.searchsorted(cum, cum[-1] * frac))
                    (x0, y0), (x1, y1) = pts[i], pts[i + 1]
                    x, y = (x0 + x1) / 2, (y0 + y1) / 2
                    if free(x, y) and all(math.hypot(x - a, y - b) > 90 for a, b in placed):
                        ang = math.degrees(math.atan2(y1 - y0, x1 - x0))
                        ang = ang - 180 if ang > 90 else ang + 180 if ang < -90 else ang
                        placed.append((x, y))
                        labels.append((x, y, ang, int(lev), k))
                        break
        w_, op = ("1.15", ".9") if index else ("1", "1") if coast else (".6", ".6")
        paths.append(f'<g stroke-width="{w_}" opacity="{op}"' + (' class="cs"' if coast else "") +
                     ("" if STATIC else f' style="--d:{T_HERO + k * .04:.2f}s"') + f">{''.join(segs)}</g>")
    lab = "".join(
        f'<text x="{n(x)}" y="{n(y)}" transform="rotate({n(a)} {n(x)} {n(y)})" dy="3"{cls("fd")}'
        f'{d(T_HERO + k * .04 + .9)}>{v}</text>' for x, y, a, v, k in labels)

    # scale bar: a round distance close to 150 px
    m_per_px = m_cell / sx
    dist = next(v for v in (250, 500, 1000, 2000, 5000, 10000) if v / m_per_px >= 90)
    bl = dist / m_per_px
    unit = (f"{dist // 1000} km" if dist >= 1000 else f"{dist} m")
    bx, by = W - F - 26 - bl, H - F - 22
    scale = (f'<g{cls("fd")}{d(1.6)}><rect x="{n(bx)}" y="{by}" width="{n(bl)}" height="5" fill="{PAPER}" stroke="{INK}" stroke-width=".8"/>'
             f'<rect x="{n(bx)}" y="{by}" width="{n(bl / 2)}" height="5" fill="{INK}"/>'
             f'<g class="m" font-size="8.5" fill="{INK}" text-anchor="middle">'
             f'<text x="{n(bx)}" y="{by - 4}">0</text><text x="{n(bx + bl / 2)}" y="{by - 4}">{n(dist / 2000) if dist >= 1000 else dist // 2}</text>'
             f'<text x="{n(bx + bl)}" y="{by - 4}">{unit}</text></g></g>')
    ax, ay = W - F - 36, F + 20
    north = (f'<g{cls("fd")}{d(1.4)} stroke="{INK}" stroke-width=".8" stroke-linejoin="round">'
             f'<path d="M{ax} {ay}l-8 34 8-7z" fill="{INK}"/><path d="M{ax} {ay}l8 34-8-7z" fill="{PAPER}"/>'
             f'<text x="{ax}" y="{ay + 50}" class="m" font-size="10" text-anchor="middle" stroke="none" fill="{INK}">N</text></g>')
    note = f"CONTOUR INTERVAL {interval} m · " + (place.upper() if place else "SYNTHETIC TERRAIN")
    note_w = tw(note, "mono", 8.5) + 14
    note_svg = (f'<g{cls("fd")}{d(1.6)}><rect x="{F + 10}" y="{H - F - 28}" width="{n(note_w)}" height="17" fill="{PAPER}" stroke="{HAIR}"/>'
                f'<text x="{F + 17}" y="{H - F - 16.5}" class="m" font-size="8.5" fill="{MUTED}">{esc(note)}</text></g>')
    ticks = "".join(f"M{x} {F}v-4M{x} {H - F}v4" for x in range(F + 43, W - F, 86)) + \
        "".join(f"M{F} {y}h-4M{W - F} {y}h4" for y in range(F + 47, H - F, 94))

    ty0 = py + 26 + 44
    panel = (f'<g{cls("ri")}{d(.25)}><rect x="{px}" y="{n(py)}" width="{n(pw)}" height="{n(ph)}" fill="{PAPER}" stroke="{INK}" stroke-width=".8"/>'
             f'<rect x="{px}" y="{n(py)}" width="5" height="{n(ph)}" fill="{RED}"/>'
             f'<text x="{px + 28}" y="{n(ty0)}" class="f" font-size="50" fill="{INK}">{name}</text>'
             f'<path d="M{px + 30} {n(ty0 + 14)}h44" stroke="{RED}" stroke-width="1.6"/>'
             + "".join(f'<text x="{px + 29}" y="{n(ty0 + 40 + 22 * i)}" class="f" font-size="15.5" fill="{INK}">{esc(t)}</text>'
                       for i, t in enumerate(tag_lines)) + "</g>")
    css = (f".c path{{fill:none;stroke:{BROWN};stroke-linejoin:round}}.c .cs path{{stroke:{TEAL}}}"
           f"#lb text{{font-family:'JetBrains Mono',monospace;font-size:8.5px;fill:#5A4532;paint-order:stroke;"
           f"stroke:{PAPER};stroke-width:3px;stroke-linejoin:round}}"
           + ("" if STATIC else ".c g path{animation:draw 1.6s ease-out both;animation-delay:var(--d)}"))
    body = (f'<rect width="{W}" height="{H}" fill="{PAPER}"/>'
            f'<clipPath id="nl"><rect x="{F}" y="{F}" width="{W - 2 * F}" height="{H - 2 * F}"/></clipPath>'
            f'<g class="c" clip-path="url(#nl)">{"".join(paths)}<g id="lb">{lab}</g></g>'
            f'<rect x="{F}" y="{F}" width="{W - 2 * F}" height="{H - 2 * F}" fill="none" stroke="{INK}" stroke-width=".9"/>'
            f'<rect x=".5" y=".5" width="{W - 1}" height="{H - 1}" fill="none" stroke="{HAIR}"/>'
            f'<path d="{ticks}" stroke="{INK}" stroke-width=".7"/>'
            + north + scale + note_svg + panel)
    write("hero.svg", svg(W, H, body, f"Animated contour map with the name {p['name']}", css=css))


# ---------------------------------------------------------------- contact buttons + footer

def button(fname, label, colour):
    w, h = round(tw(label, "mono", 12) + 50), 32
    body = (f'<g{cls("fd")}{d(1.0)}><rect x=".75" y=".75" width="{w - 1.5}" height="{h - 1.5}" rx="5" fill="{PAPER}" stroke="{INK}" stroke-width="1.2"/>'
            f'<rect x="9" y="9" width="14" height="14" fill="{colour}" stroke="{INK}" stroke-width=".7"/>'
            f'<text x="33" y="20.5" class="m" font-size="12" letter-spacing=".6" fill="{INK}">{esc(label)}</text></g>')
    write(fname, svg(w, h, body, label, fonts=("mono",)))


def footer(p):
    H = 96
    rnd = random.Random(5)
    lines = []
    for i in range(7):
        y0, amp, ph, f = 14 + i * 12, rnd.uniform(4, 9), rnd.uniform(0, 6), rnd.uniform(1.5, 3)
        pts = " ".join(f"{x} {n(y0 + amp * math.sin(ph + f * x / W * math.pi * 2) + 3 * math.sin(x / 37 + i))}"
                       for x in range(0, W + 1, 20))
        lines.append(f'<path d="M{pts}" pathLength="1"{cls("dr")}{d(T_REPOS + 1.2 + i * .05)}/>')
    msg = "Thanks for stopping by. Always happy to talk faults, maps and fieldwork."
    body = (paper(W, H) + f'<g fill="none" stroke="{BROWN}" stroke-width=".6" opacity=".35">{"".join(lines)}</g>'
            f'<rect x="{n(W / 2 - tw(msg, "fraunces", 17) / 2 - 18)}" y="33" width="{n(tw(msg, "fraunces", 17) + 36)}" height="30" fill="{PAPER}"/>'
            f'<g{cls("fd")}{d(T_REPOS + 1.4)}><text x="{W / 2}" y="54" class="f" font-size="17" fill="{INK}" text-anchor="middle">{msg}</text></g>')
    write("footer.svg", svg(W, H, body, msg))


# ---------------------------------------------------------------- map key

def swatch(i, x, y, w, h):
    col = [TEAL, RED, OCHRE, BROWN, INK][i % 5]
    kind = i % 5
    pat = [f'<rect width="6" height="6" fill="{col}" opacity=".85"/>',
           f'<path d="M-1 1l2-2M0 6l6-6M5 7l2-2" stroke="{col}" stroke-width="1.2"/>',
           f'<circle cx="1.5" cy="1.5" r="1" fill="{col}"/><circle cx="4.5" cy="4.5" r="1" fill="{col}"/>',
           f'<path d="M0 1.5h6M0 4.5h6" stroke="{col}" stroke-width=".9"/>',
           f'<path d="M0 0l6 6M6 0l-6 6" stroke="{col}" stroke-width=".7"/>'][kind]
    return (f'<pattern id="p{i}" width="6" height="6" patternUnits="userSpaceOnUse">{pat}</pattern>',
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{PAPER}"/><rect x="{x}" y="{y}" width="{w}" height="{h}" fill="url(#p{i})" stroke="{INK}" stroke-width=".8"/>')


def map_key(p):
    rows = [(clean(r["key"]), clean(r["value"])) for r in p["map_key"]]
    rows = [r for r in rows if r[0] and r[1]]
    top, rh = 44, 34
    H = top + rh * len(rows) + 18
    defs, out = [], []
    for i, (k, v) in enumerate(rows):
        y = top + i * rh
        pdef, sw = swatch(i, 36, y + 6, 36, 20)
        defs.append(pdef)
        v = wrap(v, "fraunces", 15.5, W - 250, 1)[0]
        out.append(f'<g{cls("sl")}{d(T_KEY + .15 + i * .12)}>{sw}'
                   f'<text x="92" y="{y + 21}" class="m" font-size="10.5" letter-spacing="1.2" fill="{MUTED}">{esc(k.upper())}</text>'
                   f'<text x="200" y="{y + 21.5}" class="f" font-size="15.5" fill="{INK}">{esc(v)}</text></g>')
    tw_key = tw("KEY", "mono", 11) + 3 * 3
    body = (paper(W, H) + f"<defs>{''.join(defs)}</defs>"
            f'<g{cls("fd")}{d(T_KEY)}><rect x="18" y="22" width="{W - 36}" height="{H - 36}" fill="none" stroke="{INK}" stroke-width=".9"/>'
            f'<rect x="34" y="14" width="{n(tw_key + 16)}" height="16" fill="{PAPER}"/>'
            f'<text x="42" y="26" class="m" font-size="11" letter-spacing="3" fill="{INK}">KEY</text></g>' + "".join(out))
    alt = "Map key. " + "; ".join(f"{k}: {v}" for k, v in rows)
    write("map-key.svg", svg(W, H, body, alt))
    return alt


# ---------------------------------------------------------------- tiles + stereonet

def tp_vec(trend, plunge):
    t, pl = math.radians(trend), math.radians(plunge)
    return (math.cos(pl) * math.cos(t), math.cos(pl) * math.sin(t), math.sin(pl))   # north, east, down


def vec_xy(v, R):
    """Lower-hemisphere equal-area (Schmidt) projection; SVG y points south."""
    nn, e, dn = v
    if dn < 0:
        nn, e, dn = -nn, -e, -dn
    plunge = math.degrees(math.asin(max(-1.0, min(1.0, dn))))
    trend = math.atan2(e, nn)
    r = R * math.sqrt(2) * math.sin(math.radians(90 - plunge) / 2)
    return r * math.sin(trend), -r * math.cos(trend)


def great_circle(normal, R, steps=48):
    import numpy as np
    nv = np.asarray(normal, float) / np.linalg.norm(normal)
    a = np.cross(nv, [0, 0, 1.0])
    a = a / np.linalg.norm(a) if np.linalg.norm(a) > 1e-9 else np.array([1.0, 0, 0])
    b = np.cross(nv, a)
    b = -b if b[2] < 0 else b
    pts = [vec_xy(math.cos(t) * a + math.sin(t) * b, R) for t in np.linspace(0, math.pi, steps)]
    return "M" + " ".join(f"{n(x)} {n(y)}" for x, y in pts)


def structural_data():
    """(dip_direction, dip) pairs from data/structural.csv, else a synthetic cylindrical fold."""
    f = DATA / "structural.csv"
    if f.exists():
        with f.open() as fh:
            rows = [(float(r["dip_direction"]), float(r["dip"])) for r in csv.DictReader(fh)]
        if rows:
            return rows, False
    import numpy as np
    rng = np.random.default_rng(3)
    axis = np.array(tp_vec(40, 12))                    # fold axis 040/12
    a = np.cross(axis, [0, 0, 1.0]); a /= np.linalg.norm(a)
    b = np.cross(axis, a)
    rows = []
    for th in np.r_[rng.normal(-50, 12, 13), rng.normal(45, 10, 11)]:
        pole = math.cos(math.radians(th)) * b + math.sin(math.radians(th)) * a + rng.normal(0, .05, 3)
        pole /= np.linalg.norm(pole)
        if pole[2] < 0:
            pole = -pole
        trend = math.degrees(math.atan2(pole[1], pole[0])) % 360
        plunge = math.degrees(math.asin(pole[2]))
        rows.append(((trend + 180) % 360, 90 - plunge))  # back to bedding dip direction / dip
    return rows, True


def stereonet(cx, cy, R, t0):
    import numpy as np
    rows, synthetic = structural_data()
    poles = [tp_vec((dd + 180) % 360, 90 - dip) for dd, dip in rows]
    T = sum(np.outer(v, v) for v in map(np.array, poles))
    vals, vecs = np.linalg.eigh(T)
    girdle_normal = vecs[:, 0]                       # smallest eigenvalue -> best-fit plane normal (fold axis)
    if synthetic:   # self-check: the fit recovers the fold axis the example data was built from
        assert abs(np.dot(girdle_normal, tp_vec(40, 12))) > math.cos(math.radians(8)), "girdle fit off"
    grid = []
    for dip in range(10, 90, 10):                    # N-S great circles
        for tr in (90, 270):
            grid.append(great_circle(tp_vec(tr, 90 - dip), R, 36))
    for alpha in range(10, 180, 10):                 # small circles about the N-S axis
        if alpha != 90:
            pts = [vec_xy((math.cos(math.radians(alpha)), math.sin(math.radians(alpha)) * math.cos(s),
                           math.sin(math.radians(alpha)) * math.sin(s)), R) for s in np.linspace(0, math.pi, 30)]
            grid.append("M" + " ".join(f"{n(x)} {n(y)}" for x, y in pts))
    grid.append(f"M0 {-R}V{R}M{-R} 0H{R}")
    dots = "".join(f'<circle cx="{n(x)}" cy="{n(y)}" r="2.3"{cls("po")}{d(t0 + .5 + i * .06)}/>'
                   for i, (x, y) in enumerate(vec_xy(v, R) for v in poles))
    t_gird = t0 + .6 + len(poles) * .06
    ticks = f"M0 {-R}v-5M{R} 0h4M0 {R}v4M{-R} 0h-4"
    out = (f'<g transform="translate({cx} {cy})">'
           f'<path d="{"".join(grid)}" fill="none" stroke="{BROWN}" stroke-width=".35" opacity=".45"/>'
           f'<circle r="{R}" fill="none" stroke="{INK}" stroke-width=".9"/><path d="{ticks}" stroke="{INK}" stroke-width=".9"/>'
           f'<text y="{-R - 8}" class="m" font-size="8.5" text-anchor="middle" fill="{INK}">N</text>'
           f'<g fill="{INK}">{dots}</g>'
           f'<path d="{great_circle(girdle_normal, R)}" pathLength="1" fill="none" stroke="{OCHRE}" stroke-width="1.6"{cls("dr")}{d(t_gird)}/></g>')
    return out, synthetic, len(poles)


def seismogram(x0, y0, w, t0):
    rnd = random.Random(8)
    out = []
    for k in range(3):
        y, pts = y0 + k * 22, []
        p_arr, s_arr = 0.28 + k * .07, 0.48 + k * .1
        for i in range(91):
            t = i / 90
            env = .12 + (1.6 * math.exp(-(t - p_arr) * 9) if t > p_arr else 0) + (3.2 * math.exp(-(t - s_arr) * 6) if t > s_arr else 0)
            pts.append(f"{n(x0 + t * w)} {n(y + 3.2 * env * math.sin(i * 1.9 + k) * rnd.uniform(.5, 1))}")
        out.append(f'<path d="M{" ".join(pts)}" pathLength="1"{cls("dr")}{d(t0 + .3 + k * .15)}/>')
    return f'<g fill="none" stroke="{INK}" stroke-width=".8" stroke-linejoin="round">{"".join(out)}</g>'


def contour_glyph(cx, cy, t0):
    out = []
    for k in range(1, 6):
        pts = []
        for i in range(41):
            a = i / 40 * 2 * math.pi
            r = 7.6 * k * (1 + .14 * math.sin(3 * a + k * .6) + .07 * math.cos(5 * a))
            pts.append(f"{n(cx + 1.1 * r * math.cos(a))} {n(cy + r * math.sin(a))}")
        out.append(f'<path d="M{" ".join(pts)}Z" pathLength="1" stroke-width="{1.2 if k == 5 else .7}"{cls("dr")}{d(t0 + .3 + (5 - k) * .1)}/>')
    return f'<g fill="none" stroke="{TEAL}">{"".join(out)}<circle cx="{cx}" cy="{cy}" r="2" fill="{RED}" stroke="none"/></g>'


def tile_widths(count):
    """Display widths for `count` images in one table row so the row fills the README column."""
    total = CONTENT - count * TD_PAD - 1
    base = total // count
    return [base + (1 if i < total - base * count else 0) for i in range(count)]


def tiles(p):
    H, specs = 160, []
    widths = tile_widths(len(p["tiles"]))
    for i, (t, w) in enumerate(zip(p["tiles"], widths)):
        t0 = T_TILES + i * .2
        col = COLOURS.get(t.get("colour"), INK)
        label, figure, caption = clean(t["label"]) or "", clean(t.get("figure")) or "—", clean(t.get("caption")) or ""
        gw = 96                                          # right-hand graphic column, ends 14px from the edge
        text_w = w - gw - 14 - 18 - 14
        size = 38
        while tw(figure, "fraunces", size) > text_w and size > 18:
            size -= 1
        extra, note = "", ""
        if t["id"] == "field":
            extra, synthetic, npoles = stereonet(w - 62, 86, 48, t0)
            note = "example data" if synthetic else f"n = {npoles}"
            note = f'<text x="{w - 62}" y="{H - 9}" class="m" font-size="8.5" text-anchor="middle" fill="{MUTED}">{note}</text>'
        elif t["id"] == "research":
            extra = seismogram(w - gw - 14, 58, gw, t0)
        else:
            extra = contour_glyph(w - 62, 84, t0)
        cap = "".join(f'<text x="18" y="{112 + 15 * j}" class="m" font-size="10" fill="{MUTED}">{esc(c)}</text>'
                      for j, c in enumerate(wrap(caption, "mono", 10, text_w + 8, 2)))
        body = (paper(w, H) + f'<g{cls("ri")}{d(t0)}><rect x="1" y="1" width="{w - 2}" height="4" rx="2" fill="{col}"/>'
                f'<text x="18" y="32" class="m" font-size="10.5" letter-spacing="2" fill="{col}">{esc(label)}</text>'
                + count_up(18, 88, figure, t0 + .3, f'font-family="Fraunces,Georgia,serif" font-size="{size}" fill="{INK}"')
                + cap + "</g>" + extra + note)
        alt = f"{label.title()}: {figure if figure != chr(0x2014) else 'no figure yet'}, {caption}."
        if t["id"] == "field":
            alt += " Stereonet of poles to bedding with a best-fit girdle" + (" (example data)." if synthetic else ".")
        write(f"tile-{t['id']}.svg", svg(w, H, body, alt))
        specs.append((t, w, alt))
    return specs


# ---------------------------------------------------------------- repo cards

def thumb_data(name, w, h):
    f = DATA / "thumbs" / f"{name}.png"
    if not f.exists():
        return None
    from PIL import Image
    im = Image.open(f).convert("RGB")
    scale = max(w * 2 / im.width, h * 2 / im.height)          # 2x for sharpness, cover-crop to the slot
    im = im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS)
    left, top = (im.width - w * 2) // 2, (im.height - h * 2) // 2
    im = im.crop((left, top, left + w * 2, top + h * 2))
    for fmt, kw in (("PNG", {"optimize": True}), ("JPEG", {"quality": 82}), ("JPEG", {"quality": 60})):
        buf = io.BytesIO()
        im.save(buf, fmt, **kw)
        if buf.tell() < 40_000:
            return f"data:image/{fmt.lower()};base64,{base64.b64encode(buf.getvalue()).decode()}"
    im = im.resize((w, h))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=60)
    return f"data:image/jpeg;base64,{base64.b64encode(buf.getvalue()).decode()}"


def featured(p):
    out = []
    for r in p["featured_repos"]:
        name = clean(r.get("name"))
        if name:
            out.append({"name": name, "demo_url": clean(r.get("demo_url")), "description": clean(r.get("description")),
                        "demo_label": clean(r.get("demo_label")) or "live demo"})
    return out


def repo_cards(p):
    user = p["github_username"]
    stats = json.loads((DATA / "repos.json").read_text()) if (DATA / "repos.json").exists() else {}
    repos = featured(p)
    CW, TH = 425, 130
    any_thumb = any((DATA / "thumbs" / f"{r['name'].split('/')[-1]}.png").exists() for r in repos)
    for old in CARDS.glob("repo-*.svg"):
        old.unlink()
    for i, r in enumerate(repos):
        short = r["name"].split("/")[-1]
        s = stats.get(r["name"], {})
        r["url"] = s.get("html_url") or f"https://github.com/{r['name'] if '/' in r['name'] else f'{user}/{short}'}"
        t0 = T_REPOS + (i % 2) * .15 + (i // 2) * .35
        oy = TH if any_thumb else 0
        top = ""
        if any_thumb:
            data = thumb_data(short, CW - 2, TH)
            top = (f'<clipPath id="tc"><rect x="1" y="1" width="{CW - 2}" height="{TH + 6}" rx="5"/></clipPath>'
                   + (f'<image href="{data}" x="1" y="1" width="{CW - 2}" height="{TH}" preserveAspectRatio="xMidYMid slice" clip-path="url(#tc)"/>'
                      if data else
                      f'<pattern id="hp" width="8" height="8" patternUnits="userSpaceOnUse"><path d="M0 8l8-8" stroke="{BROWN}" stroke-width=".5" opacity=".4"/></pattern>'
                      f'<rect x="1" y="1" width="{CW - 2}" height="{TH}" fill="url(#hp)" clip-path="url(#tc)"/>')
                   + f'<path d="M1 {TH + 1}H{CW - 1}" stroke="{HAIR}"/>')
        desc = r["description"] or clean(s.get("description")) or "No description yet."   # profile wording wins
        lines = wrap(desc, "fraunces", 13.5, CW - 40, 2)
        stars = s.get("stars", 0)
        star_txt = str(stars)
        sw = tw(star_txt, "mono", 11)
        # topic pills
        pills, px_ = [], 20
        for tpc in s.get("topics", []):
            pw = tw(tpc, "mono", 9.5) + 16
            if px_ + pw > CW - 20:
                break
            pills.append(f'<rect x="{n(px_)}" y="{oy + 100}" width="{n(pw)}" height="17" rx="8.5" fill="{TEAL}" fill-opacity=".1" stroke="{TEAL}" stroke-width=".7"/>'
                         f'<text x="{n(px_ + 8)}" y="{oy + 111.5}" class="m" font-size="9.5" fill="{INK}">{esc(tpc)}</text>')
            px_ += pw + 6
        # language bar + legend
        langs = s.get("languages", {})
        total = sum(langs.values()) or 1
        shares = sorted(((k, v / total) for k, v in langs.items()), key=lambda kv: -kv[1])
        palette = iter(["#9A8F80", "#4B6A88", "#B5A48A", "#7A6E62"])
        segs, bar, x = [], [], 20
        by = oy + 130          # pill row always reserved so cards in a row share one height
        for k, share in shares:
            colr = LANG_COLOURS.get(k) or next(palette, "#9A8F80")
            segs.append((k, share, colr))
            bar.append(f'<rect x="{n(x)}" y="{by}" width="{n((CW - 40) * share)}" height="7" fill="{colr}"/>')
            x += (CW - 40) * share
        bar = "".join(bar) or f'<rect x="20" y="{by}" width="{CW - 40}" height="7" fill="{HAIR}"/>'
        legend, lx = [], 20
        for k, share, colr in segs[:3]:
            txt = f"{k} {share * 100:.0f}%" if share >= .005 else f"{k} <1%"
            legend.append(f'<circle cx="{n(lx + 4)}" cy="{by + 23}" r="3.5" fill="{colr}"/>'
                          f'<text x="{n(lx + 12)}" y="{by + 26.5}" class="m" font-size="9.5" fill="{INK}">{esc(txt)}</text>')
            lx += tw(txt, "mono", 9.5) + 26
        pushed = s.get("pushed_at")
        upd = f"updated {datetime.fromisoformat(pushed.replace('Z', '+00:00')).strftime('%d %b %Y')}" if pushed else ""
        H = by + 44
        star = (f'<path transform="translate({n(CW - 20 - sw - 16)} {oy + 23}) scale(.62)" fill="{OCHRE}" stroke="{INK}" stroke-width="1.1" '
                f'd="M10 0l2.9 6.2 6.6.8-4.9 4.6 1.3 6.6L10 15l-5.9 3.2 1.3-6.6L.5 7l6.6-.8z"/>')
        body = (paper(CW, H) + top +
                f'<text x="20" y="{oy + 36}" class="f" font-size="20" fill="{INK}">{esc(wrap(short, "fraunces", 20, CW - 100, 1)[0])}</text>'
                + star + f'<text x="{CW - 20}" y="{oy + 34}" class="m" font-size="11" text-anchor="end" fill="{INK}">{star_txt}</text>'
                + "".join(f'<text x="20" y="{oy + 62 + 18 * j}" class="f" font-size="13.5" fill="{INK}">{esc(l)}</text>'
                          for j, l in enumerate(lines))
                + "".join(pills)
                + f'<g{cls("gx")}{d(t0 + .45)}>{bar}</g>' + "".join(legend)
                + f'<text x="{CW - 20}" y="{by + 26.5}" class="m" font-size="9.5" text-anchor="end" fill="{MUTED}">{upd}</text>')
        body = f'<g{cls("ri")}{d(t0)}>{body}</g>'
        r["alt"] = f"{short}: {desc} Languages: " + (", ".join(f"{k} {sh * 100:.0f}%" for k, sh, _ in segs[:3]) or "none") + "."
        r["card"] = f"repo-{short}.svg"
        write(r["card"], svg(CW, H, body, r["alt"]))
    return repos


# ---------------------------------------------------------------- activity (only when SHOW_ACTIVITY)

def activity_cards():
    c = json.loads((DATA / "contributions.json").read_text())
    days = c["days"]
    months = sorted(c["monthly"])[-12:]
    vals = [c["monthly"][m] for m in months]
    best = max(range(len(vals)), key=vals.__getitem__)
    H, bw, gap, base, chart_h = 210, 38, 12, 170, 120
    top = max(vals) or 1
    bars = []
    for i, (m, v) in enumerate(zip(months, vals)):
        x, h = 36 + i * (bw + gap), max(1, v / top * chart_h)
        colr = RED if i == best else TEAL
        bars.append(f'<rect x="{x}" y="{n(base - h)}" width="{bw}" height="{n(h)}" fill="{colr}"{cls("gy")}{d(4 + i * .06)}/>'
                    f'<text x="{x + bw / 2}" y="{base + 15}" class="m" font-size="9" text-anchor="middle" fill="{MUTED}">'
                    f'{datetime.strptime(m, "%Y-%m").strftime("%b").upper()}</text>')
        if i == best:
            bars.append(f'<g{cls("fd")}{d(4.8)}><text x="{x + bw / 2}" y="{n(base - h - 6)}" class="m" font-size="11" text-anchor="middle" fill="{RED}">{v}</text></g>')
    active = sum(1 for dd in days if dd["count"] > 0)
    bd = c["best_day"]
    stats = [("CURRENT STREAK", f"{c['current_streak']} day{'' if c['current_streak'] == 1 else 's'}"), ("ACTIVE DAYS", str(active)),
             ("BUSIEST DAY", f"{bd['count']} on {datetime.fromisoformat(bd['date']).strftime('%d %b')}")]
    sx = 36 + 12 * (bw + gap) + 20
    st = "".join(f'<text x="{sx}" y="{50 + i * 50}" class="m" font-size="9.5" letter-spacing="1.2" fill="{MUTED}">{k}</text>'
                 f'<text x="{sx}" y="{72 + i * 50}" class="f" font-size="19" fill="{INK}">{esc(v)}</text>' for i, (k, v) in enumerate(stats))
    body = paper(W, H) + f'<path d="M30 {base}H{sx - 20}" stroke="{INK}" stroke-width=".8"/>' + "".join(bars) + st
    write("activity-monthly.svg", svg(W, H, body, f"Monthly contributions for the last 12 months; best month {months[best]} with {vals[best]}."))

    cell, step = 11, 14
    first = date.fromisoformat(days[0]["date"])
    rects = []
    for dd in days:
        dt = date.fromisoformat(dd["date"])
        row = dt.isoweekday() % 7                      # Sunday on top, like GitHub
        col = ((dt - first).days + first.isoweekday() % 7) // 7
        lvl = dd.get("level", 0)
        fill = HAIR if lvl == 0 else TEAL
        op = ("", ' fill-opacity=".35"', ' fill-opacity=".6"', ' fill-opacity=".8"', "")[min(lvl, 4)]
        rects.append(f'<rect x="{36 + col * step}" y="{30 + row * step}" width="{cell}" height="{cell}" rx="2" fill="{fill}"{op}'
                     f'{cls("po")}{d(4.4 + col * .025 + row * .004)}/>')
    Hg = 30 + 7 * step + 20
    write("activity-graph.svg", svg(W, Hg, paper(W, Hg) + "".join(rects),
                                    f"Contribution graph: {active} active days in the last year.", fonts=("mono",)))


# ---------------------------------------------------------------- README

def readme(p, key_alt, tile_specs, repos):
    c = p["contact"]
    link = lambda u: hesc(u, quote=True)
    out = [f'<p align="center"><img src="cards/hero.svg" width="{W}" alt="Animated contour map with the name '
           f'{hesc(p["name"])} and the tagline: {hesc(clean(p["tagline"]) or "")}"></p>', ""]
    btns = [(clean(c.get("linkedin_url")), "btn-linkedin.svg", "LinkedIn"),
            (clean(c.get("email")) and f"mailto:{clean(c['email'])}", "btn-email.svg", "Email"),
            (clean(c.get("cv_or_portfolio_url")), "btn-cv.svg", "CV and portfolio")]
    btns = [b for b in btns if b[0]]
    if btns:
        out += ['<p align="center">', *(f'<a href="{link(u)}"><img src="cards/{f}" height="32" alt="{a}"></a>' for u, f, a in btns),
                "</p>", ""]
    out += [f'<p align="center"><img src="cards/map-key.svg" width="{W}" alt="{hesc(key_alt)}"></p>', "", "<table><tr>"]
    for t, w, alt in tile_specs:
        img = f'<img src="cards/tile-{t["id"]}.svg" width="{w}" alt="{hesc(alt)}">'
        href = clean(t.get("link"))
        out.append(f'<td valign="top"><a href="{link(href)}">{img}</a></td>' if href else f'<td valign="top">{img}</td>')
    out += ["</tr></table>", "", "<h3>Featured work</h3>", "", "<table>"]
    cw = tile_widths(2)
    for i in range(0, len(repos), 2):
        out.append("<tr>")
        for j, r in enumerate(repos[i:i + 2]):
            links = [f'<a href="{link(r["url"])}">repo</a>']
            if r["demo_url"]:
                links.append(f'<a href="{link(r["demo_url"])}">{hesc(r["demo_label"])}</a>')
            out.append(f'<td valign="top"><a href="{link(r["url"])}"><img src="cards/{r["card"]}" width="{cw[j]}" '
                       f'alt="{hesc(r["alt"])}"></a><br><sub>{DOT.join(links)}</sub></td>')
        out.append("</tr>")
    out.append("</table>")
    for title, key in (("Experience", "experience"), ("University projects", "projects")):
        rows = [e for e in p.get(key, []) if clean(e.get("role"))]
        if not rows:
            continue
        out += ["", f"<h3>{title}</h3>", "", "<table>"]
        for e in rows:
            where = ", ".join(x for x in (clean(e.get("organisation")), clean(e.get("place"))) if x)
            sub = DOT.join(x for x in (where, clean(e.get("dates"))) if x)
            out.append(f'<tr><td width="36%" valign="top"><b>{hesc(clean(e["role"]))}</b><br><sub>{hesc(sub)}</sub></td>'
                       f'<td valign="top">{hesc(clean(e.get("description")) or "")}</td></tr>')
        out.append("</table>")
    out += ["", "<details><summary><b>How I got here</b></summary>", "<br>", "", "<table>"]
    for t in p["timeline"]:
        if clean(t.get("event")):
            out.append(f'<tr><td valign="top" width="80"><b>{hesc(clean(t.get("year")) or "")}</b></td><td valign="top">{hesc(clean(t["event"]))}</td></tr>')
    out += ["</table>", "</details>", ""]
    if p.get("SHOW_ACTIVITY"):
        out += ["<br>", "", f'<p align="center"><img src="cards/activity-monthly.svg" width="{W}" alt="Monthly contribution bars for the last 12 months"></p>',
                f'<p align="center"><img src="cards/activity-graph.svg" width="{W}" alt="Contribution graph for the last year"></p>', ""]
    out += ["<br>", "", f'<p align="center"><img src="cards/footer.svg" width="{W}" alt="Faint contour lines with a closing line: '
            f'Thanks for stopping by. Always happy to talk faults, maps and fieldwork."></p>', ""]
    if clean(c.get("email")):
        out += [f'<p align="center"><a href="mailto:{link(clean(c["email"]))}"><img src="cards/btn-email.svg" height="32" alt="Email"></a></p>', ""]
    text = "\n".join(out)
    assert all('alt="' in tag for tag in re.findall(r"<img [^>]*>", text)), "every <img> needs alt text"
    (ROOT / "README.md").write_text(text, encoding="utf-8")


def main():
    if "--fonts" in sys.argv or not (FONTS / "metrics.json").exists():
        build_fonts()
    p = json.loads((DATA / "profile.json").read_text(encoding="utf-8"))
    if "--daily" in sys.argv:
        repo_cards(p)
        if p.get("SHOW_ACTIVITY"):
            activity_cards()
        return
    for f in CARDS.glob("activity-*.svg"):
        f.unlink()
    hero(p)
    button("btn-linkedin.svg", "LINKEDIN", TEAL)
    button("btn-email.svg", "EMAIL", RED)
    button("btn-cv.svg", "CV / PORTFOLIO", OCHRE)
    footer(p)
    key_alt = map_key(p)
    tile_specs = tiles(p)
    repos = repo_cards(p)
    if p.get("SHOW_ACTIVITY"):
        activity_cards()
    readme(p, key_alt, tile_specs, repos)
    for f in sorted(CARDS.glob("*.svg")):
        kb = f.stat().st_size / 1024
        print(f"{f.name:28s} {kb:7.1f} KB{'  OVER 150 KB' if kb > 150 else ''}")


if __name__ == "__main__":
    main()
