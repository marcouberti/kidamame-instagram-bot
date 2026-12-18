"""Fact reel: a few animals/plants from different places, one very short fact each, vertical 1080x1920 mp4.

Same clean layout as the promo reel: each fact is one short line at the top (words popping in) under the
animal's name, over the fact's illustration on its sampled color; the illustrations swipe in one after
the other. Then the closing card shared with the promo (template/cta.html), with an animal sound.
Soundtrack: a song and/or a nature ambience, by [reel] mix, plus an animal sound (see audio.py).

Short facts: data/short_facts.json ({"en": {fact id: "short *hook* line"}}), else [reel] placeholders;
texts given with --facts win over both.
Frames are captured with Chromium (template/reel.html) and encoded with ffmpeg.
"""

from __future__ import annotations

import json
import random
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Optional

from .colors import resolve_color
from .core import ROOT, Entry, Freshness, Post, pick_mix
from .render import render_html, title_of

FPS = 30
DEFAULTS = {
    "facts": 3,                 # animals per reel, one fact (and illustration) each
    "slide_seconds": 0.45,      # an illustration swiping in
    "words_per_second": 2.6,    # reading pace of the big line
    "min_fact_seconds": 2.8,    # each fact on screen at least this long
    "cta_seconds": 3.5,         # closing card (shared with the promo reel, texts in [promo])
    # Stand-ins for facts without a short text. *word* = highlighted.
    "placeholders": [
        "It can hear with its *feet*.",
        "Its ears work like *air conditioners*.",
        "It talks in rumbles *we can't hear*.",
    ],
}


def settings(cfg: dict) -> dict:
    return {**DEFAULTS, **cfg.get("reel", {})}


def reel_post(eligible: list[dict], cfg: dict, state: dict, fresh: Freshness, rng: random.Random,
              chosen: Optional[list[dict]] = None) -> Post:
    """`facts` animals/plants from different places (like a mix carousel), one fresh fact each;
    or the `chosen` items."""
    if chosen:
        return Post(format="reel", entries=[Entry(i, fresh.one_fact(i, rng)) for i in chosen], cycle=fresh.round)
    post = pick_mix(eligible, cfg, state, fresh, rng, n=settings(cfg)["facts"])
    post.format = "reel"
    return post


SHORT_FACTS = ROOT / "data" / "short_facts.json"


@lru_cache(maxsize=1)
def load_short_facts() -> dict:
    return json.loads(SHORT_FACTS.read_text(encoding="utf-8")) if SHORT_FACTS.exists() else {}


def short_texts(post: Post, cfg: dict, override: Optional[list[str]] = None) -> list[str]:
    lang = cfg.get("content", {}).get("language", "en")
    shorts = load_short_facts().get(lang, {})
    placeholders = settings(cfg)["placeholders"]
    out = []
    for n, e in enumerate(post.entries):
        given = override[n] if override and n < len(override) else None
        if not given and e.fact["id"] not in shorts:
            print(f"No short text for {e.fact['id']} in {SHORT_FACTS.name}: using a placeholder")
        out.append(given or shorts.get(e.fact["id"]) or placeholders[n % len(placeholders)])
    return out


def build_reel_context(post: Post, cfg: dict, values: dict[str, str], rc: dict, items: list[dict],
                       rng: random.Random, texts: list[str], images: str = "fact") -> dict:
    """images: "fact" = each fact's own illustration, "cover" = the animal's main illustration."""
    from .promo import Pool, cta_context, promo_settings, words

    colors = cfg.get("colors", {})
    slide = rc["slide_seconds"]
    stagger = promo_settings(cfg)["word_stagger"]

    facts, t = [], 0.0
    for n, (e, text) in enumerate(zip(post.entries, texts)):
        n_words = len(text.replace("|", "").split())
        length = max(rc["min_fact_seconds"], 1.2 + n_words / rc["words_per_second"])
        start, end = t, t + length
        use_cover = images == "cover" and e.item.get("cover")
        image = ROOT / (e.item["cover"] if use_cover else e.fact["image"])
        facts.append({
            "name": title_of(e.item, cfg),
            "image": image.resolve().as_uri(),
            "bg": resolve_color(image, e.item["id"] if use_cover else e.fact["id"], colors),
            "start": round(start, 3),
            "end": round(end, 3),
            # The first illustration is there from frame 0; the others swipe in before their text.
            "enter": round(max(0.0, start - slide), 3) if n else None,
            "label_at": round(start + 0.1, 3),
            "words": words(text, start + (0.15 if n == 0 else 0.25), stagger),
            # Lengths of the swipe, the pops and the fade-out (shorter in the rush reel).
            "slide": slide, "pop": 0.45, "rise": 0.35, "out": 0.25, "out_at": round(end - 0.3, 3),
        })
        t = end
    cta_at = round(t + promo_settings(cfg)["cta_fade"], 3)  # it dissolves in after the last line
    duration = round(cta_at + rc["cta_seconds"], 2)
    return {
        "reel": {
            "facts": facts,
            "slide": slide,
            "cta_at": cta_at,
            "duration": duration,
        },
        "cta": cta_context(Pool(items, cfg, rng), promo_settings(cfg), values, cta_at, duration),
        "handle": values["handle"],
        "app_name": values["app_name"],
        "facts_count": values["facts_count"],
    }


def make_reel(post: Post, cfg: dict, values: dict[str, str], out_dir: Path, items: list[dict],
              music: Optional[Path] = None, rng: Optional[random.Random] = None,
              texts: Optional[list[str]] = None, mix: Optional[str] = None, song: Optional[Path] = None,
              sound: Optional[Path] = None, images: Optional[str] = None):
    """items: the eligible items, for the closing card's wall of illustrations.
    texts: short facts to show instead of the facts' own (see short_texts).
    mix: ambience, music or music_only (default: [reel] mix; see audio.py). music: the ambience file.
    Returns (video path, audio plan)."""
    from . import audio

    rng = rng or random.Random()
    rc = settings(cfg)
    lines = short_texts(post, cfg, texts)
    context = build_reel_context(post, cfg, values, rc, items, rng, lines, images or rc.get("images", "fact"))
    r = context["reel"]
    # Soundtrack: a song and/or a random ambience (the animals come from different places), and an
    # animal sound when the closing card is in.
    plan = audio.plan(cfg, mix or audio.configured_mix(cfg, "reel"), r["duration"], rng, bed=music, song=song)
    sound = sound or audio.random_sound(cfg, rng)
    soundtrack = audio.build_soundtrack(cfg, out_dir / "soundtrack.wav", r["duration"], plan.beds,
                                        [(sound, r["cta_at"] - 0.05)] if sound else [])
    print("Facts: " + " / ".join(l.replace("*", "") for l in lines)
          + f" | audio: {plan.mix} ({plan.describe()}) | sound: {sound.name if sound else 'none'}")
    # Cover image for Instagram: the first fact with its line complete.
    cover_at = min(r["facts"][0]["end"] - 0.4, 2.2)
    video = capture_video("reel.html", context, r["duration"], out_dir, soundtrack, 1.0, cover_at=cover_at)
    return video, plan


def capture_video(template_name: str, context: dict, duration: float, out_dir: Path,
                  music: Optional[Path], music_volume: float, cover_at: float) -> Path:
    """Render template/<template_name> frame by frame into out_dir/reel.mp4 (+ cover.jpg at cover_at).

    The page must expose window.seek(t) and window.fitText(); all motion is CSS animations.
    """
    from playwright.sync_api import sync_playwright

    out_dir.mkdir(parents=True, exist_ok=True)
    template_path = ROOT / "template" / template_name
    render_file = template_path.parent / f".render-{template_path.stem}.html"
    render_file.write_text(render_html(template_path, context), encoding="utf-8")

    video = out_dir / "reel.mp4"
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-"]
    if music:
        fade_out = max(0.0, duration - 1.5)
        cmd += ["-stream_loop", "-1", "-i", str(music),
                "-af", f"afade=t=in:st=0:d=0.3,afade=t=out:st={fade_out:.2f}:d=1.5,volume={music_volume}"]
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    cmd += ["-map", "0:v", "-map", "1:a", "-t", str(duration), "-r", str(FPS),
            "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-profile:v", "high",
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart", str(video)]

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=1)
            page.goto(render_file.resolve().as_uri(), wait_until="load")
            page.evaluate("document.fonts.ready.then(() => true)")
            page.evaluate("Promise.all([...document.images].map(i => i.decode().catch(() => null)))")
            page.evaluate("window.fitText()")
            ffmpeg = subprocess.Popen(cmd, stdin=subprocess.PIPE)
            try:
                for i in range(int(round(duration * FPS))):
                    page.evaluate(f"window.seek({i / FPS})")
                    ffmpeg.stdin.write(page.screenshot(type="jpeg", quality=92))
            finally:
                ffmpeg.stdin.close()
                if ffmpeg.wait() != 0:
                    raise RuntimeError("ffmpeg failed")
            page.evaluate(f"window.seek({cover_at})")
            page.screenshot(path=str(out_dir / "cover.jpg"), type="jpeg", quality=92)
            browser.close()
    finally:
        render_file.unlink(missing_ok=True)
    print(f"Music: {music.name if music else 'none (silent)'} | duration: {duration}s")
    return video
