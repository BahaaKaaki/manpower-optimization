"""Generate the desktop app icons (CPC mark on a dark tile) for Tauri and the web favicon.

Run from the repo root:

    python scripts/make_app_icon.py

Writes every file Tauri bundles (``desktop/src-tauri/icons``: 32/64/128/256/512 PNGs,
``icon.ico`` for Windows, ``icon.icns`` for macOS) plus ``desktop/public/favicon.png``.

From 96 px up the icon uses CPC's own artwork: the mark is cut out of the official white
logo (``desktop/public/cpc-logo.png``, 595x421, from the header of cpcholding.com) and
placed on a dark tile. Below 96 px those thin lines blur into grey, so the small sizes
(taskbar, title bar, small file icons) use a simplified redraw of the same mark with fewer,
thicker arcs, drawn as vector geometry at 4x and downsampled. Windows picks the matching
size from the ICO. If CPC supplies a vector logo, drop it in as a PNG of 1024 px or more
and rerun this script.
"""

from __future__ import annotations

import functools
import math
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

REPO_ROOT = Path(__file__).resolve().parent.parent
ICONS_DIR = REPO_ROOT / "desktop" / "src-tauri" / "icons"
FAVICON_PATH = REPO_ROOT / "desktop" / "public" / "favicon.png"
OFFICIAL_LOGO = REPO_ROOT / "desktop" / "public" / "cpc-logo.png"
# Sizes from here up use CPC's own artwork; smaller ones use the simplified redraw.
OFFICIAL_MIN_SIZE = 96
MARK_HEIGHT = 0.62  # share of the tile the mark is tall
MARK_SHIFT_X = 0.02  # optical centring: a C carries its weight on the left

SUPERSAMPLE = 4
# Matches the app chrome (sidebar #0f1114, home cover #070a0d); the CPC mark is white.
TILE_TOP = (30, 38, 46)
TILE_BOTTOM = (12, 16, 21)
MARK = (255, 255, 255)

ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
PNG_OUTPUTS = {
    "32x32.png": 32,
    "64x64.png": 64,
    "128x128.png": 128,
    "128x128@2x.png": 256,
    "icon.png": 512,
}


def _vertical_gradient(size: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    column = Image.new("RGB", (1, size))
    for y in range(size):
        t = y / max(1, size - 1)
        column.putpixel((0, y), tuple(round(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    return column.resize((size, size))


def _solid(size: int, color: tuple[int, int, int], alpha: Image.Image) -> Image.Image:
    return Image.merge("RGBA", (*Image.new("RGB", (size, size), color).split(), alpha))


def _mark_mask(size: int, *, lines: int, line_width: float, cx: float, cy: float, radius: float) -> Image.Image:
    """Alpha mask of the CPC mark: concentric arcs forming a C whose opening is a "<"
    chevron with a solid inner face, arc ends cut on a slant. Image y grows downward."""
    R = radius
    mask = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(mask)

    inner = 0.42 * R
    radii = [R] if lines == 1 else [R - k * (R - inner) / (lines - 1) for k in range(lines)]
    stroke = line_width * R
    for r in radii:
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), outline=255, width=max(1, round(stroke)))

    vertex = (cx - 0.20 * R, cy)
    top_tip = (cx + 0.40 * R, cy - 0.62 * R)
    bottom_tip = (cx + 0.40 * R, cy + 0.62 * R)
    on_circle = (cx + math.cos(math.radians(80)) * R, cy - math.sin(math.radians(80)) * R)
    top_cut = (top_tip[0] + 1.6 * (on_circle[0] - top_tip[0]), top_tip[1] + 1.6 * (on_circle[1] - top_tip[1]))
    bottom_cut = (top_cut[0], cy + (cy - top_cut[1]))
    draw.polygon(
        [vertex, top_tip, top_cut, (size * 2, -size), (size * 2, size * 2), bottom_cut, bottom_tip],
        fill=0,
    )

    band = 0.15 * R

    def left_normal(p, q, dist):
        dx, dy = q[0] - p[0], q[1] - p[1]
        length = math.hypot(dx, dy)
        return (-dy / length * dist, dx / length * dist)

    n_top = left_normal(top_tip, vertex, band)
    n_bottom = left_normal(vertex, bottom_tip, band)
    draw.polygon(
        [
            top_tip,
            vertex,
            bottom_tip,
            (bottom_tip[0] + n_bottom[0], bottom_tip[1] + n_bottom[1]),
            (vertex[0] - band / math.sin(math.atan2(0.62, 0.60)), vertex[1]),
            (top_tip[0] + n_top[0], top_tip[1] + n_top[1]),
        ],
        fill=255,
    )

    clip = Image.new("L", (size, size), 0)
    ImageDraw.Draw(clip).ellipse((cx - R - stroke, cy - R - stroke, cx + R + stroke, cy + R + stroke), fill=255)
    return ImageChops.multiply(mask, clip)


@functools.lru_cache(maxsize=1)
def _official_mark() -> Image.Image | None:
    """The concentric-arc mark cut out of the official logo (the part left of the "CPC"
    lettering), trimmed to its ink. None if the logo file is missing or empty."""
    if not OFFICIAL_LOGO.exists():
        return None
    logo = Image.open(OFFICIAL_LOGO).convert("RGBA")
    alpha = logo.getchannel("A")
    width, height = logo.size

    def column_has_ink(x: int) -> bool:
        return alpha.crop((x, 0, x + 1, height)).getbbox() is not None

    start = next((x for x in range(width) if column_has_ink(x)), None)
    if start is None:
        return None
    end, gap = start, 0
    for x in range(start, width):
        if column_has_ink(x):
            end, gap = x, 0
        else:
            gap += 1
            if gap > 12:  # the gap between the mark and the lettering
                break
    mark = logo.crop((start, 0, end + 1, height))
    ink = mark.getchannel("A").getbbox()
    return mark.crop(ink) if ink else None


def _variant(size: int) -> dict[str, float]:
    if size <= 20:
        return {"lines": 2, "line_width": 0.20}
    if size <= 32:
        return {"lines": 3, "line_width": 0.14}
    if size <= 64:
        return {"lines": 4, "line_width": 0.085}
    return {"lines": 6, "line_width": 0.05}


def render_icon(size: int) -> Image.Image:
    s = size * SUPERSAMPLE
    margin, corner = 0.045, 0.21
    inset = round(s * margin)

    tile_alpha = Image.new("L", (s, s), 0)
    ImageDraw.Draw(tile_alpha).rounded_rectangle((inset, inset, s - 1 - inset, s - 1 - inset), radius=round(s * corner), fill=255)
    canvas = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    canvas.paste(_vertical_gradient(s, TILE_TOP, TILE_BOTTOM).convert("RGBA"), (0, 0), tile_alpha)

    # Faint top-edge highlight so the tile reads on dark taskbars too.
    edge = Image.new("L", (s, s), 0)
    ImageDraw.Draw(edge).rounded_rectangle(
        (inset, inset, s - 1 - inset, s - 1 - inset), radius=round(s * corner), outline=70, width=max(1, s // 160)
    )
    edge = ImageChops.multiply(edge, _vertical_gradient(s, (255, 255, 255), (0, 0, 0)).convert("L"))
    canvas.alpha_composite(_solid(s, (255, 255, 255), edge))

    official = _official_mark() if size >= OFFICIAL_MIN_SIZE else None
    if official is None:
        mark = _mark_mask(s, cx=0.565 * s, cy=0.50 * s, radius=0.31 * s, **_variant(size))
        canvas.alpha_composite(_solid(s, MARK, mark))
        return canvas.resize((size, size), Image.LANCZOS)

    # Official artwork: resample straight from the source to the final size (one pass).
    tile = canvas.resize((size, size), Image.LANCZOS)
    mark_height = max(1, round(size * MARK_HEIGHT))
    mark_width = max(1, round(official.width * mark_height / official.height))
    mark_image = official.resize((mark_width, mark_height), Image.LANCZOS)
    left = round((size - mark_width) / 2 + size * MARK_SHIFT_X)
    top = round((size - mark_height) / 2)
    tile.alpha_composite(mark_image, (left, top))
    return tile


def main() -> None:
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    renders = {size: render_icon(size) for size in sorted(set(ICO_SIZES) | set(PNG_OUTPUTS.values()) | {1024})}

    for name, size in PNG_OUTPUTS.items():
        renders[size].save(ICONS_DIR / name)

    # Windows: one ICO holding every size, each drawn for its size (not scaled from 256).
    renders[256].save(
        ICONS_DIR / "icon.ico",
        sizes=[(size, size) for size in ICO_SIZES],
        append_images=[renders[size] for size in ICO_SIZES if size != 256],
    )
    # macOS bundle icon.
    renders[1024].save(ICONS_DIR / "icon.icns")
    # Browser tab icon for the web build and the Vite dev server.
    renders[64].save(FAVICON_PATH)

    print(f"Wrote icons to {ICONS_DIR} and {FAVICON_PATH}")


if __name__ == "__main__":
    main()
