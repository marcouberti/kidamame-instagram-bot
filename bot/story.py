"""Story image of a carousel post: its cover slide as a card on a blurred copy of itself, 1080x1920.

Reels need no image: their mp4 (9:16, under 60 s) is published as the story as it is. Stories cannot
carry a caption or a link through the APIs, so the image says where to find the post.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .core import ROOT

W, H = 1080, 1920
CARD_W = 900
RADIUS = 40
YELLOW = (255, 200, 74)
INK = (255, 248, 235)
DARK = (43, 38, 32)
FONT = ROOT / "template" / "fonts" / "Baloo2-Variable.ttf"


def _font(size: int, weight: str = "ExtraBold") -> ImageFont.FreeTypeFont:
    font = ImageFont.truetype(str(FONT), size)
    try:
        font.set_variation_by_name(weight)
    except (OSError, ValueError):
        pass
    return font


def _center_text(draw: ImageDraw.ImageDraw, y: int, text: str, font, fill) -> int:
    box = draw.textbbox((0, 0), text, font=font)
    draw.text(((W - (box[2] - box[0])) / 2 - box[0], y - box[1]), text, font=font, fill=fill)
    return y + (box[3] - box[1])


def _sparkle(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill) -> None:
    """A four-pointed star with curved-in sides (a sparkle), radius r."""
    import math

    points = []
    for k in range(64):
        a = 2 * math.pi * k / 64
        # |cos|^3 / |sin|^3 astroid-like shape: long thin points, pinched sides
        c, s_ = math.cos(a), math.sin(a)
        points.append((cx + r * math.copysign(abs(c) ** 3, c), cy + r * math.copysign(abs(s_) ** 3, s_)))
    draw.polygon(points, fill=fill)


def make_story_image(cover: Path, out: Path, top: str = "New post!", bottom: str = "Swipe through it on our profile",
                     sparkles: bool = True) -> Path:
    slide = Image.open(cover).convert("RGB")

    # Background: the slide enlarged to fill the screen, blurred and darkened.
    scale = max(W / slide.width, H / slide.height)
    bg = slide.resize((round(slide.width * scale), round(slide.height * scale)), Image.LANCZOS)
    left, upper = (bg.width - W) // 2, (bg.height - H) // 2
    bg = bg.crop((left, upper, left + W, upper + H)).filter(ImageFilter.GaussianBlur(48))
    bg = Image.blend(bg, Image.new("RGB", (W, H), (0, 0, 0)), 0.45)

    # The slide as a card with rounded corners and a soft shadow.
    card_h = round(slide.height * CARD_W / slide.width)
    card = slide.resize((CARD_W, card_h), Image.LANCZOS)
    mask = Image.new("L", card.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, CARD_W - 1, card_h - 1), RADIUS, fill=255)
    x, y = (W - CARD_W) // 2, (H - card_h) // 2 + 40
    shadow = Image.new("L", (W, H), 0)
    ImageDraw.Draw(shadow).rounded_rectangle((x, y + 24, x + CARD_W, y + card_h + 24), RADIUS, fill=150)
    bg.paste((0, 0, 0), (0, 0), shadow.filter(ImageFilter.GaussianBlur(30)))
    bg.paste(card, (x, y), mask)

    draw = ImageDraw.Draw(bg)
    # A big bold title above the card, with two sparkles beside it...
    title_font = _font(104)
    box = draw.textbbox((0, 0), top, font=title_font)
    tw, th = box[2] - box[0], box[3] - box[1]
    ty = y - th - 70
    draw.text(((W - tw) / 2 - box[0], ty - box[1]), top, font=title_font, fill=YELLOW)
    if sparkles:
        cy = ty + th / 2
        _sparkle(draw, (W - tw) / 2 - 62, cy - 10, 34, YELLOW)
        _sparkle(draw, (W - tw) / 2 - 112, cy + 30, 16, INK)
        _sparkle(draw, (W + tw) / 2 + 62, cy + 10, 34, YELLOW)
        _sparkle(draw, (W + tw) / 2 + 110, cy - 32, 16, INK)
    # ...and where to find the post, under it.
    _center_text(draw, y + card_h + 70, bottom, _font(46, "Bold"), INK)

    out.parent.mkdir(parents=True, exist_ok=True)
    bg.save(out, "JPEG", quality=92, subsampling=0)
    return out
