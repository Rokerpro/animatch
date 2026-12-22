"""Draw the 1200x630 preview image for a taste card or compatibility result."""

from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from app.schemas.taste_card import CompatData, TasteCardData

SIZE = (1200, 630)
MARGIN = 80
GRAPHITE, PAPER, MUTED, LAVENDER = "#0e0f11", "#f4f3f0", "#9c9da6", "#a99bff"


def _font(size: int) -> ImageFont.FreeTypeFont:
    # shortcut: Pillow's bundled font is Latin only, bundle a font file if Japanese
    # text is ever drawn here.
    return ImageFont.load_default(size)


def _wrap(draw: ImageDraw.ImageDraw, text: str, size: int, lines: int) -> str:
    """Break text to the card width, ending with an ellipsis if it doesn't fit."""
    font, width = _font(size), SIZE[0] - 2 * MARGIN
    out: list[str] = [""]
    for word in text.split():
        trial = f"{out[-1]} {word}".strip()
        if draw.textlength(trial, font=font) <= width or not out[-1]:
            out[-1] = trial
        elif len(out) < lines:
            out.append(word)
        else:
            out[-1] += "..."
            break
    return "\n".join(out)


def render_card(data: TasteCardData | CompatData) -> bytes:
    if isinstance(data, TasteCardData):
        small, title = f"{data.username}'s taste", data.archetype
        body, foot = data.roast, ", ".join(data.top_genres)
    else:
        small, title = f"{data.username_a} and {data.username_b}", f"{data.match}%"
        body, foot = data.summary, "Compare your taste too"

    image = Image.new("RGB", SIZE, GRAPHITE)
    draw = ImageDraw.Draw(image)
    draw.text((MARGIN, 72), _wrap(draw, small, 34, 1), MUTED, _font(34))
    title_size = 84 if len(title) <= 24 else 56
    draw.text(
        (MARGIN, 134), _wrap(draw, title, title_size, 2), PAPER, _font(title_size)
    )
    draw.multiline_text(
        (MARGIN, 300), _wrap(draw, body, 34, 4), PAPER, _font(34), spacing=14
    )
    draw.text((MARGIN, 530), _wrap(draw, foot, 28, 1), MUTED, _font(28))
    brand = _font(34)
    match_width = draw.textlength("Match", font=brand)
    x = SIZE[0] - MARGIN - match_width
    draw.text((x, 526), "Match", LAVENDER, brand)
    draw.text((x - draw.textlength("Ani", font=brand), 526), "Ani", PAPER, brand)
    buffer = BytesIO()
    image.save(buffer, "PNG", optimize=True)
    return buffer.getvalue()
