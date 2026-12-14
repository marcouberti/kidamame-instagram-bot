"""Rush reel: the fact reel with ~20 animals, faster and faster; vertical 1080x1920 mp4.

Same layout as the fact reel (template/reel.html): each animal's name and a very short fact at the top
over the fact's illustration, the illustrations swiping in one after the other, then the closing card.
The first animals stay on screen as long as the fact reel's, long enough to read the line; then each one
is shorter than the one before, faster and faster: the last ones flash by in a few frames (nobody reads
them, it is the rush that counts; the caption lists every fact).

Length of animal i (x = i / (count - 1), from 0 to 1): its reading time (as in the fact reel) times
(last_seconds / reading time) ** (x ** curve). curve 1 = plain exponential; above 1, the first ones keep
their reading time longer and the speed-up comes later and harder.

Only animals with a short fact (data/short_facts.json), and not the items in [rush] skip (plants, places,
things). Soundtrack: [rush] mix (see audio.py), an animal sound on the closing card.
"""

from __future__ import annotations

import random
import string
from pathlib import Path
from typing import Optional

from .colors import resolve_color
from .core import ROOT, Entry, Post, place_ids
from .reel import FPS, capture_video, load_short_facts
from .reel import settings as reel_settings
from .render import title_of

DEFAULTS = {
    "count": 20,              # animals per reel
    "last_seconds": 0.1,      # the last animal on screen (the first ones: their reading time)
    "curve": 1.3,             # how late the speed-up comes (1 = right from the start)
    "cta_seconds": 4.6,       # closing card (shared with the promo reel, texts in [promo])
    "skip": [],               # item ids that are not animals
}


def settings(cfg: dict) -> dict:
    return {**DEFAULTS, **cfg.get("rush", {})}


def _short(cfg: dict) -> dict:
    return load_short_facts().get(cfg.get("content", {}).get("language", "en"), {})


def rush_post(eligible: list[dict], cfg: dict, posts: list[dict], rng: random.Random,
              n: Optional[int] = None, chosen: Optional[list[dict]] = None) -> Post:
    """n animals with a short fact, one fact each, the places taking turns (never two of a place in a
    row while others are left); animals of the last rush reel only if there are not enough others.
    Or the `chosen` items, in their order."""
    rc = settings(cfg)
    shorts = _short(cfg)
    last = next((p for p in reversed(posts) if p.get("format") == "rush"), {})
    recent_items, recent_facts = set(last.get("item_ids", [])), set(last.get("fact_ids", []))

    def fact_of(item: dict) -> dict:
        facts = [f for f in item["facts"] if f["id"] in shorts] or item["facts"]
        fresh = [f for f in facts if f["id"] not in recent_facts] or facts
        return rng.choice(fresh)

    if not chosen:
        n = n or int(rc["count"])
        skip = set(rc["skip"]) | set(place_ids(cfg).values())
        pool = [i for i in eligible if i["id"] not in skip and any(f["id"] in shorts for f in i["facts"])]
        rng.shuffle(pool)
        pool.sort(key=lambda i: i["id"] in recent_items)  # stable: shuffled, the recent ones last
        by_scene: dict[str, list[dict]] = {}
        for item in pool:
            by_scene.setdefault(item["scene"], []).append(item)
        scenes = list(by_scene)
        rng.shuffle(scenes)
        chosen = []
        while len(chosen) < n and any(by_scene.values()):
            for scene in scenes:
                if len(chosen) < n and by_scene[scene]:
                    chosen.append(by_scene[scene].pop(0))
    return Post(format="rush", entries=[Entry(i, fact_of(i)) for i in chosen], cycle=0)


def short_text(entry: Entry, cfg: dict) -> str:
    """The fact's short line, else the start of its full text."""
    text = _short(cfg).get(entry.fact["id"])
    if text:
        return text
    lang = cfg.get("content", {}).get("language", "en")
    print(f"No short text for {entry.fact['id']}: using its full text")
    return entry.fact["text"][lang].strip()


def lengths(reading: list[float], last: float, curve: float) -> list[float]:
    """Seconds on screen of each animal (see the module's docstring), at least 3 frames."""
    n = len(reading)
    out = []
    for i, read in enumerate(reading):
        x = i / max(1, n - 1)
        out.append(max(3 / FPS, read * (last / read) ** (x ** curve)))
    return out


def build_rush_context(post: Post, cfg: dict, values: dict[str, str], wall: list[dict],
                       rng: random.Random) -> dict:
    """The context of template/reel.html: per animal, the swipe, pops and fade shrink with its time."""
    from .promo import Pool, cta_context, promo_settings, words

    rc, fc = settings(cfg), reel_settings(cfg)
    colors = cfg.get("colors", {})
    stagger = promo_settings(cfg)["word_stagger"]
    texts = [short_text(e, cfg) for e in post.entries]
    n_words = [len(t.replace("|", "").split()) for t in texts]
    reading = [max(fc["min_fact_seconds"], 1.2 + w / fc["words_per_second"]) for w in n_words]

    facts, t = [], 0.0
    for n, (e, text, length, w) in enumerate(zip(post.entries, texts, lengths(reading, rc["last_seconds"], rc["curve"]), n_words)):
        # Snapped to frames, so that the cuts fall on a frame.
        start, end = t, round((t + length) * FPS) / FPS
        length = end - start
        k = min(1.0, length / fc["min_fact_seconds"])  # 1 = a readable one, as in the fact reel
        slide = round(fc["slide_seconds"] * k, 3) if length >= 0.3 else 0.0
        image = ROOT / e.fact["image"]
        facts.append({
            "name": title_of(e.item, cfg),
            "image": image.resolve().as_uri(),
            "bg": resolve_color(image, e.fact["id"], colors),
            "start": round(start, 3),
            "end": round(end, 3),
            "enter": round(max(0.0, start - slide), 3) if n else None,
            "label_at": round(start + 0.1 * k, 3),
            # The words pop in one after the other while there is time, then all at once.
            "words": words(text, start + (0.15 if n == 0 else 0.25 * k), stagger * k if k > 0.5 else 0.0),
            "slide": slide,
            "pop": round(max(0.06, 0.45 * k), 3),
            "rise": round(max(0.06, 0.35 * k), 3),
            "out": round(0.25 * k, 3) if k > 0.5 else 0.0,
            "out_at": round(end - (0.3 * k if k > 0.5 else 0.0), 3),
        })
        t = end
    cta_at = round(t, 3)
    duration = round(cta_at + rc["cta_seconds"], 2)
    return {
        "reel": {"facts": facts, "slide": fc["slide_seconds"], "cta_at": cta_at, "duration": duration},
        "cta": cta_context(Pool(wall, cfg, rng), promo_settings(cfg), values, cta_at, duration),
        "handle": values["handle"],
        "app_name": values["app_name"],
        "facts_count": values["facts_count"],
    }


def caption_facts(post: Post, cfg: dict) -> str:
    """Every animal with its short fact, numbered: for the ones that were too fast to read."""
    lines = []
    for n, e in enumerate(post.entries, start=1):
        name = string.capwords(title_of(e.item, cfg).lower())
        lines.append(f"{n}. {name}: {short_text(e, cfg).replace('*', '').replace('| ', '')}")
    return "\n".join(lines)


def make_rush(post: Post, cfg: dict, values: dict[str, str], out_dir: Path, wall: list[dict],
              rng: Optional[random.Random] = None, mix: Optional[str] = None, song: Optional[Path] = None,
              sound: Optional[Path] = None, music: Optional[Path] = None):
    """wall: the eligible items, for the closing card. Returns (video path, audio plan)."""
    from . import audio

    rng = rng or random.Random()
    context = build_rush_context(post, cfg, values, wall, rng)
    r = context["reel"]
    plan = audio.plan(cfg, mix or audio.configured_mix(cfg, "rush"), r["duration"], rng, bed=music, song=song)
    sound = sound or audio.random_sound(cfg, rng)
    soundtrack = audio.build_soundtrack(cfg, out_dir / "soundtrack.wav", r["duration"], plan.beds,
                                        [(sound, r["cta_at"] - 0.05)] if sound else [])
    times = ", ".join(f"{f['end'] - f['start']:.2f}" for f in r["facts"])
    print(f"Rush: {len(r['facts'])} animals in {r['cta_at']:.1f}s ({times}) | "
          f"audio: {plan.mix} ({plan.describe()}) | sound: {sound.name if sound else 'none'}")
    # Cover image for Instagram: the first fact with its line complete.
    cover_at = min(r["facts"][0]["end"] - 0.4, 2.2)
    video = capture_video("reel.html", context, r["duration"], out_dir, soundtrack, 1.0, cover_at=cover_at)
    return video, plan
