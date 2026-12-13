"""Promo reel: a short app teaser for parents, vertical 1080x1920 mp4.

Timeline: a hook line for parents -> a pitch line ("400+ wild facts...") -> closing card with the app.
Behind the two lines runs a montage of many illustrations that starts slow and keeps speeding up,
ordered by color so it sweeps through the palette instead of flashing. Captured like the fact reel
(template/promo.html, see reel.capture_video).
"""

from __future__ import annotations

import colorsys
import random
import re
from pathlib import Path
from typing import Optional

from .colors import resolve_color
from .core import ROOT
from .reel import FPS, capture_video, pick_music

DEFAULTS = {
    # Texts: see [promo] in config.toml. *word* = highlighted, {facts} = number of facts.
    "hooks": ["Looking for a *calm* app for your kid?"],
    "pitch_title": "{facts}+ *wild* facts",
    "pitch_text": "about animals and plants from all over the world",
    "tagline": "Calm nature facts for *curious* kids",
    "features": [],
    # Timing, in seconds.
    "hook_at": 0.15,
    "hook_end": 3.7,
    "pitch_at": 3.9,
    "pitch_end": 7.7,
    "montage_end": 7.9,
    "cta_seconds": 5.0,
    "word_stagger": 0.07,
    # Montage: the first image stays start_interval seconds, each next one `acceleration` times as long,
    # down to min_interval (1/15 s = 15 images a second at the peak).
    "start_interval": 0.6,
    "acceleration": 0.88,
    "min_interval": 1 / 15,
}


def montage_schedule(end: float, start_interval: float, acceleration: float, min_interval: float) -> list[tuple]:
    """(start, end) of each montage image, snapped to frames; the last one lasts until `end`."""
    times, t, dt = [], 0.0, start_interval
    while t < end - 1e-6:
        a, b = round(t * FPS) / FPS, round(min(t + dt, end) * FPS) / FPS
        if b > a:
            times.append((a, b))
        t += dt
        dt = max(min_interval, dt * acceleration)
    return times


def words(text: str, start: float, stagger: float) -> list[dict]:
    """Each word of `text` with its pop-in time; *word* marks highlighted words, | a line break."""
    out = []
    for w in text.split():
        if w == "|":
            out.append({"br": True})
            continue
        hi = w.startswith("*") or w.rstrip(".,!?").endswith("*")
        n = sum(1 for o in out if not o.get("br"))
        out.append({"text": w.replace("*", ""), "hi": hi, "br": False, "at": round(start + n * stagger, 3)})
    return out


def hue_key(rgb: str) -> tuple:
    r, g, b = (int(c) / 255 for c in rgb.split(","))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    return (h if s > 0.12 else 1.1, l)


def build_promo_context(cfg: dict, items: list[dict], values: dict[str, str], pc: dict,
                        rng: random.Random, hook: Optional[str] = None) -> dict:
    colors = cfg.get("colors", {})
    schedule = montage_schedule(pc["montage_end"], pc["start_interval"], pc["acceleration"], pc["min_interval"])

    pool = []
    for item in items:
        pool.append((item["cover"], item["id"]))
        pool += [(f["image"], f["id"]) for f in item["facts"]]
    pool = [(p, k) for p, k in dict(pool).items() if (ROOT / p).exists()]
    picked = rng.sample(pool, min(len(schedule), len(pool)))
    images = [{"src": (ROOT / p).resolve().as_uri(), "bg": resolve_color(ROOT / p, k, colors)} for p, k in picked]
    # Slow images first in a random order, then the fast run sorted by color: a smooth palette sweep.
    slow = sum(1 for a, b in schedule if b - a > 0.2)
    images = images[:slow] + sorted(images[slow:], key=lambda i: hue_key(i["bg"]))
    for img, (a, b) in zip(images, schedule):
        img["start"], img["end"] = a, b

    fmt = {"facts": values["facts_count"]}
    hook_text = hook or rng.choice(pc["hooks"])
    pitch_title = pc["pitch_title"].format(**fmt)
    stagger = pc["word_stagger"]
    cta_at = pc["montage_end"]
    return {
        "promo": {
            "images": images,
            "montage_end": pc["montage_end"],
            "hook": {"words": words(hook_text, pc["hook_at"], stagger), "end": pc["hook_end"]},
            "pitch": {
                "title": words(pitch_title, pc["pitch_at"], stagger),
                "text": pc["pitch_text"].format(**fmt),
                "text_at": round(pc["pitch_at"] + stagger * len(pitch_title.replace("|", "").split()) + 0.15, 3),
                "end": pc["pitch_end"],
            },
            "tagline": words(pc["tagline"].format(**fmt), cta_at + 0.55, stagger),
            "features": [{"text": f, "at": round(cta_at + 1.3 + n * 0.12, 3)} for n, f in enumerate(pc["features"])],
            "pill_at": round(cta_at + 1.45 + 0.12 * len(pc["features"]), 3),
            "tiles": [i["src"] for i in rng.sample(images, len(images))][:42],
            "cta_at": cta_at,
            "duration": round(cta_at + pc["cta_seconds"], 2),
        },
        "hook_text": re.sub(r"\*|\s\|", "", hook_text),
        "handle": values["handle"],
        "app_name": values["app_name"],
        "facts_count": values["facts_count"],
    }


def make_promo(cfg: dict, items: list[dict], values: dict[str, str], out_dir: Path,
               music: Optional[Path] = None, rng: Optional[random.Random] = None,
               hook: Optional[str] = None) -> tuple[Path, dict]:
    rng = rng or random.Random()
    pc = {**DEFAULTS, **cfg.get("promo", {})}
    rc = cfg.get("reel", {})
    context = build_promo_context(cfg, items, values, pc, rng, hook)
    duration = context["promo"]["duration"]
    print(f"Hook: {context['hook_text']} | images: {len(context['promo']['images'])}")
    video = capture_video("promo.html", context, duration, out_dir,
                          music or pick_music({"music_dir": rc.get("music_dir", "data/music")}, rng),
                          rc.get("music_volume", 0.8), cover_at=1.2)
    return video, context
