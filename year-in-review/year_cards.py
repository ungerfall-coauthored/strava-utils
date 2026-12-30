"""Shared 1080×1920 dark card layout for year-in-review infographics."""

from __future__ import annotations

import io
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

WIDTH, HEIGHT = 1080, 1920
MARGIN = 60
BG = (18, 18, 35)
PANEL = (26, 26, 46)
ORANGE = (252, 76, 2)
WHITE = (230, 230, 230)
GREY = (160, 160, 160)
GRID = (45, 45, 78)
BODY_TOP = 360
STATS_TOP = 1560
FOOTER_TOP = 1830

# Bundled with matplotlib, so cards render the same on every machine.
_FONT_DIR = Path(matplotlib.get_data_path()) / "fonts" / "ttf"


def hex_color(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


DARK_RC = {
    "figure.facecolor": hex_color(BG),
    "axes.facecolor": hex_color(BG),
    "savefig.facecolor": hex_color(BG),
    "text.color": hex_color(WHITE),
    "axes.labelcolor": hex_color(GREY),
    "axes.edgecolor": hex_color(GRID),
    "xtick.color": hex_color(GREY),
    "ytick.color": hex_color(GREY),
    "grid.color": hex_color(GRID),
    "font.family": "DejaVu Sans",
}


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
    return ImageFont.truetype(str(_FONT_DIR / name), size)


def dark_style():
    """Context manager for matplotlib figures drawn in the card theme."""
    return plt.rc_context(DARK_RC)


def figure_to_image(fig, width: int | None = None, height: int | None = None) -> Image.Image:
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", facecolor=fig.get_facecolor())
    plt.close(fig)
    buffer.seek(0)
    image = Image.open(buffer).convert("RGB")
    if width and height and image.size != (width, height):
        image = image.resize((width, height), Image.LANCZOS)
    return image


@dataclass(frozen=True)
class Stat:
    value: str
    label: str


def _wrap(draw: ImageDraw.ImageDraw, text: str, typeface, max_width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if current and draw.textlength(candidate, font=typeface) > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines


def _fit(image: Image.Image, width: int, height: int) -> Image.Image:
    scale = min(width / image.width, height / image.height)
    size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    return image.resize(size, Image.LANCZOS) if size != image.size else image


def render_card(title: str, year: int, subtitle: str = "", body: Image.Image | None = None,
                stats: Sequence[Stat] = (), attribution: str = "", label: str | None = None,
                full_bleed: bool = False) -> Image.Image:
    """Compose a card; ``body`` is scaled to fit between the header and the stats."""
    canvas = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([(0, 0), (WIDTH, 8)], fill=ORANGE)

    draw.text((MARGIN, 56), (label or f"{year} · Year in review").upper(),
              font=font(28, bold=True), fill=ORANGE)
    y = 104
    title_font = font(64, bold=True)
    for line in _wrap(draw, title, title_font, WIDTH - 2 * MARGIN)[:2]:
        draw.text((MARGIN, y), line, font=title_font, fill=WHITE)
        y += 78
    if subtitle:
        subtitle_font = font(30)
        y += 6
        for line in _wrap(draw, subtitle, subtitle_font, WIDTH - 2 * MARGIN)[:3]:
            draw.text((MARGIN, y), line, font=subtitle_font, fill=GREY)
            y += 42

    body_top = max(BODY_TOP, y + 30)
    body_bottom = (STATS_TOP if stats else FOOTER_TOP) - 30
    if body is not None and body_bottom > body_top:
        left = 0 if full_bleed else MARGIN
        box_width = WIDTH - 2 * left
        fitted = _fit(body, box_width, body_bottom - body_top)
        canvas.paste(fitted, (left + (box_width - fitted.width) // 2,
                              body_top + (body_bottom - body_top - fitted.height) // 2))

    if stats:
        stats = list(stats)[:3]
        column = (WIDTH - 2 * MARGIN) // len(stats)
        label_font = font(26)
        for index, stat in enumerate(stats):
            center = MARGIN + column * index + column // 2
            if index:
                x = MARGIN + column * index
                draw.line([(x, STATS_TOP + 10), (x, STATS_TOP + 190)], fill=GRID, width=2)
            size = 60
            while size > 32 and draw.textlength(stat.value, font=font(size, bold=True)) > column - 24:
                size -= 2
            draw.text((center, STATS_TOP + 60), stat.value, font=font(size, bold=True), fill=WHITE,
                      anchor="mm")
            for offset, line in enumerate(_wrap(draw, stat.label, label_font, column - 30)[:2]):
                draw.text((center, STATS_TOP + 125 + offset * 34), line, font=label_font,
                          fill=GREY, anchor="mm")

    draw.line([(MARGIN, FOOTER_TOP - 14), (WIDTH - MARGIN, FOOTER_TOP - 14)], fill=GRID, width=2)
    small = font(22)
    for offset, line in enumerate(_wrap(draw, attribution, small, WIDTH - 2 * MARGIN - 200)[:2]):
        draw.text((MARGIN, FOOTER_TOP + offset * 30), line, font=small, fill=GREY)
    draw.text((WIDTH - MARGIN, FOOTER_TOP), "strava-utils", font=small, fill=GREY, anchor="ra")
    return canvas
