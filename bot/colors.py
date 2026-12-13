"""Background color sampling and smooth gradient helpers."""

from __future__ import annotations

import colorsys
import re
from pathlib import Path

from PIL import Image

# Defaults, overridable in config.toml [colors].
DEFAULTS = {
    "lightness": 0.15,       # background lightness (0 to 1): low = dark, white text stays readable
    "max_saturation": 0.42,  # cap so the color stays deep and never neon
    "min_saturation": 0.12,  # below this the sampled color counts as "neutral" (white, gray)
    "fallback": "#3a2a1f",   # warm brand brown, used when the whole illustration is neutral
    "fallback_saturation": 0.22,
}


def _avg(path: Path, bottom_only: bool) -> tuple[float, float, float]:
    with Image.open(path) as im:
        im = im.convert("RGB").resize((64, 64), Image.BOX)
        if bottom_only:
            im = im.crop((0, 52, 64, 64))  # bottom ~20%: where the image meets the background
        r, g, b = im.resize((1, 1), Image.BOX).getpixel((0, 0))
    return r / 255, g / 255, b / 255


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def deep_tone(path: Path, settings: dict | None = None) -> tuple[int, int, int]:
    """Dark background tone sampled from the bottom edge of an illustration.

    Keeps the hue of the bottom edge, forces a low lightness and caps the saturation.
    If the bottom edge is neutral (white snow, gray sky) it uses the hue of the whole image;
    if that is neutral too, the warm brand fallback.
    """
    cfg = {**DEFAULTS, **(settings or {})}
    h, _, s = colorsys.rgb_to_hls(*_avg(path, bottom_only=True))
    if s < cfg["min_saturation"]:
        h, _, s = colorsys.rgb_to_hls(*_avg(path, bottom_only=False))
        if s < cfg["min_saturation"]:
            h, _, _ = colorsys.rgb_to_hls(*(c / 255 for c in hex_to_rgb(cfg["fallback"])))
            s = cfg["fallback_saturation"]
        else:
            s = max(s, cfg["fallback_saturation"])
    r, g, b = colorsys.hls_to_rgb(h, cfg["lightness"], min(s, cfg["max_saturation"]))
    return round(r * 255), round(g * 255), round(b * 255)


def resolve_color(path: Path, key: str, cfg_colors: dict) -> str:
    """'r, g, b' string for CSS rgb()/rgba(). Manual overrides in [colors.overrides] win."""
    override = (cfg_colors.get("overrides") or {}).get(key)
    if override and re.fullmatch(r"#?[0-9a-fA-F]{6}", override):
        rgb = hex_to_rgb(override)
    else:
        rgb = deep_tone(path, {k: v for k, v in cfg_colors.items() if k in DEFAULTS})
    return ", ".join(str(c) for c in rgb)


def eased_stops(rgb: str, start: float, end: float, reverse: bool = False, steps: int = 18) -> str:
    """CSS gradient stops on a smoothstep curve: no visible edge where the fade starts or ends."""
    stops = []
    for i in range(steps + 1):
        t = i / steps
        a = t * t * (3 - 2 * t)
        if reverse:
            a = 1 - a
        stops.append(f"rgba({rgb}, {a:.3f}) {start + (end - start) * t:.1f}%")
    return ", ".join(stops)


def fade_mask(start: float = 55, end: float = 100, steps: int = 18) -> str:
    """CSS mask: opaque until `start`%, then fades out to transparent at `end`% (eased)."""
    stops = []
    for i in range(steps + 1):
        t = i / steps
        a = 1 - t * t * (3 - 2 * t)
        stops.append(f"rgba(0,0,0,{a:.3f}) {start + (end - start) * t:.1f}%")
    return "linear-gradient(180deg, " + ", ".join(stops) + ")"
