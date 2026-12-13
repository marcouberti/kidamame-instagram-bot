"""Reel: an animated carousel of one animal/plant as a vertical mp4 (1080x1920, H.264 + AAC).

Timeline: cover (on screen from the first frame) -> one scene per fact, sliding in like a carousel,
each word lighting up at reading pace -> closing card with the app. Background music is a random
track from [reel] music_dir (silent if the folder is empty). Frames are captured with Chromium
(template/reel.html) and encoded with ffmpeg.
"""

from __future__ import annotations

import random
import re
import subprocess
from pathlib import Path
from typing import Optional

from .colors import resolve_color
from .core import ROOT, Post
from .render import render_html, scene_name, title_of

FPS = 30
MUSIC_EXTENSIONS = {".mp3", ".m4a", ".aac", ".wav", ".ogg", ".flac"}
DEFAULTS = {
    "music_dir": "data/music",
    "music_volume": 0.8,
    "cover_seconds": 2.8,      # cover on screen before the first fact slides in
    "slide_seconds": 0.55,     # length of a scene transition
    "words_per_second": 3.6,   # reading pace: how long each fact stays on screen
    "min_fact_seconds": 5.5,
    "cta_seconds": 3.2,
}


def word_times(text: str, start: float, duration: float) -> list[dict]:
    """When each word lights up, spreading `duration` by word length plus pauses after punctuation."""
    words = text.split()
    weights = []
    for w in words:
        weight = len(re.sub(r"\W", "", w)) + 2
        if re.search(r"[.!?]$", w):
            weight += 8
        elif re.search(r"[,;:]$", w):
            weight += 4
        weights.append(weight)
    total = sum(weights) or 1
    times, acc = [], 0.0
    for w, weight in zip(words, weights):
        times.append({"text": w, "at": round(start + duration * acc / total, 3)})
        acc += weight
    return times


def pick_music(rc: dict, rng: Optional[random.Random] = None) -> Optional[Path]:
    folder = ROOT / rc["music_dir"]
    tracks = sorted(p for p in folder.glob("*") if p.suffix.lower() in MUSIC_EXTENSIONS) if folder.is_dir() else []
    return (rng or random.Random()).choice(tracks) if tracks else None


def build_reel_context(post: Post, cfg: dict, values: dict[str, str], rc: dict) -> dict:
    lang = cfg.get("content", {}).get("language", "en")
    colors = cfg.get("colors", {})
    item = post.cover_item
    slide = rc["slide_seconds"]
    cover_end = rc["cover_seconds"]

    facts, t = [], cover_end
    for number, e in enumerate(post.entries, start=1):
        text = e.fact["text"][lang].strip()
        reading = max(rc["min_fact_seconds"], len(text.split()) / rc["words_per_second"])
        start, end = t, round(t + slide + reading, 2)
        image = ROOT / e.fact["image"]
        facts.append({
            "number": number,
            "text": text,
            "image": image.resolve().as_uri(),
            "bg": resolve_color(image, e.fact["id"], colors),
            "start": round(start, 2),
            "end": end,
            "words": word_times(text, start + slide + 0.2, reading * 0.85),
        })
        t = end
    cover = ROOT / item["cover"]
    return {
        "reel": {
            "title": title_of(item, cfg),
            "scene_name": scene_name(cfg, item["scene"]),
            "cover": cover.resolve().as_uri(),
            "cover_bg": resolve_color(cover, item["id"], colors),
            "cover_end": cover_end,
            "facts": facts,
            "cta_at": t,
            "slide": slide,
            "duration": round(t + slide + rc["cta_seconds"], 2),
        },
        "handle": values["handle"],
        "app_name": values["app_name"],
        "facts_count": values["facts_count"],
    }


def make_reel(post: Post, cfg: dict, values: dict[str, str], out_dir: Path,
              music: Optional[Path] = None, rng: Optional[random.Random] = None) -> Path:
    from playwright.sync_api import sync_playwright

    rc = {**DEFAULTS, **cfg.get("reel", {})}
    out_dir.mkdir(parents=True, exist_ok=True)
    context = build_reel_context(post, cfg, values, rc)
    duration = context["reel"]["duration"]

    template_path = ROOT / "template" / "reel.html"
    render_file = template_path.parent / ".render-reel.html"
    render_file.write_text(render_html(template_path, context), encoding="utf-8")

    music = music or pick_music(rc, rng)
    video = out_dir / "reel.mp4"
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-"]
    if music:
        fade_out = max(0.0, duration - 1.5)
        cmd += ["-stream_loop", "-1", "-i", str(music),
                "-af", f"afade=t=in:st=0:d=0.3,afade=t=out:st={fade_out:.2f}:d=1.5,volume={rc['music_volume']}"]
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
            page.evaluate("window.fitText()")
            ffmpeg = subprocess.Popen(cmd, stdin=subprocess.PIPE)
            try:
                for i in range(int(duration * FPS)):
                    page.evaluate(f"window.seek({i / FPS})")
                    ffmpeg.stdin.write(page.screenshot(type="jpeg", quality=92))
            finally:
                ffmpeg.stdin.close()
                if ffmpeg.wait() != 0:
                    raise RuntimeError("ffmpeg failed")
            # Cover image for Instagram: the cover scene after the title bounce.
            page.evaluate("window.seek(1.6)")
            page.screenshot(path=str(out_dir / "cover.jpg"), type="jpeg", quality=92)
            browser.close()
    finally:
        render_file.unlink(missing_ok=True)
    print(f"Music: {music.name if music else 'none (silent)'} | duration: {duration}s")
    return video
