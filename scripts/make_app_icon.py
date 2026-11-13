"""Generate the desktop app icons (CPC mark on a dark tile) for Tauri and the web favicon.

Run from the repo root:

    python scripts/make_app_icon.py

Writes every file Tauri bundles (``desktop/src-tauri/icons``: 32/64/128/256/512 PNGs,
``icon.ico`` for Windows, ``icon.icns`` for macOS) plus ``desktop/public/favicon.png``.

The CPC concentric-arc "C" is drawn as vector geometry at 4x and downsampled, so each
size is anti-aliased. Small sizes (16-64 px) get fewer, thicker arcs so the mark stays
readable in the taskbar and the title bar; Windows picks the matching size from the ICO.
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

REPO_ROOT = Path(__file__).resolve().parent.parent
ICONS_DIR = REPO_ROOT / "desktop" / "src-tauri" / "icons"
FAVICON_PATH = REPO_ROOT / "desktop" / "public" / "favicon.png"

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

    mark = _mark_mask(s, cx=0.565 * s, cy=0.50 * s, radius=0.31 * s, **_variant(size))
    canvas.alpha_composite(_solid(s, MARK, mark))
    return canvas.resize((size, size), Image.LANCZOS)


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
