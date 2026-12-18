"""Promo reel: a short app teaser for parents, vertical 1080x1920 mp4.

Timeline: a hook line for parents -> a pitch line ("400+ wild facts...") -> closing card with the app.
Behind the two lines runs a montage of illustrations, in one of several styles
(template/promo/<style>.html, data from the builders below):

  classic  one title illustration per place, full screen, slowly dissolving into the next (calm)
  grid     one illustration in the middle, its neighbours peeking in; the camera slowly pulls back to a huge grid
  wall     the camera gliding diagonally, at a constant speed, over a huge tilted wall of illustrations
  tour     one stage per place, gliding slowly from one to the next while its pictures drift by: calm
           (classic and tour have their own timing, see STYLE_TIMING)

Captured frame by frame like the fact reel (see reel.capture_video): all motion is CSS animations,
and the per-element keyframes are generated here.
"""

from __future__ import annotations

import math
import random
import re
from pathlib import Path
from typing import Callable, Optional

from .colors import resolve_color
from .core import OUT_DIR, ROOT
from . import audio
from .reel import capture_video

STYLES = ["classic", "grid", "wall", "tour"]
THUMBS = OUT_DIR.parent / ".cache" / "thumbs"

DEFAULTS = {
    # Texts: see [promo] in config.toml. *word* = highlighted, {facts} = number of facts.
    "hooks": ["Looking for a *calm* app for your kid?"],
    "pitch_title": "{facts}+ *wild* facts",
    "pitch_text": "about animals and plants from all over the world",
    "tagline": "Calm nature facts for *curious* kids",
    "features": [],
    "styles": STYLES,
    # Timing, in seconds.
    "hook_at": 0.15,
    "hook_end": 3.7,
    "pitch_at": 3.9,
    "pitch_end": 7.7,
    "montage_end": 8.5,
    "cta_seconds": 3.5,
    "word_stagger": 0.07,
    # Seconds the closing card takes to dissolve in (ending at montage_end): also in the fact and rush reels.
    "cta_fade": 0.8,
}

# The calm styles, like the app: 4 random places, 2.8 s each. The hook stays for the first two, the
# pitch for the others. To make them shorter, take places away, not time from each.
CALM = {"places": 4, "hook_end": 5.4, "pitch_at": 5.8, "pitch_end": 10.4, "montage_end": 11.2}

# Timing of single styles, over DEFAULTS ([promo] in config.toml still wins).
STYLE_TIMING = {
    "classic": {**CALM, "dissolve": 0.9},   # seconds to dissolve from one illustration to the next
    "tour": {
        **CALM,
        "tour_glide": 0.9,   # seconds to glide from one place to the next
        "tour_drift": 70,    # speed of the row of pictures, px/s
    },
}


# ---------------------------------------------------------------------------------------------
# Helpers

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


def thumb(rel: str, size: int) -> str:
    """URL of a size x size copy of an illustration (cached): hundreds of full-size images would not fit
    in the browser's memory."""
    from PIL import Image

    dest = THUMBS / str(size) / rel.replace("/", "__")
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(ROOT / rel) as im:
            im.convert("RGB").resize((size, size), Image.LANCZOS).save(dest, quality=86)
    return dest.resolve().as_uri()


def full(rel: str) -> str:
    return (ROOT / rel).resolve().as_uri()


def keyframes(name: str, stops: list[tuple[float, str]]) -> str:
    """@keyframes rule from (percent, declarations) stops."""
    body = " ".join(f"{max(0.0, min(100.0, p)):.3f}% {{ {css} }}" for p, css in stops)
    return f"@keyframes {name} {{ {body} }}"


def anim(name: str, start: float, end: float, fill: str = "", easing: str = "linear") -> str:
    return f"animation: {name} {end - start:.3f}s {easing} {start:.3f}s {fill}".rstrip() + ";"


def ease_out(u: float, power: float = 3) -> float:
    return 1 - (1 - u) ** power


class Pool:
    """Every illustration (covers and facts) of the eligible items."""

    def __init__(self, items: list[dict], cfg: dict, rng: random.Random):
        self.rng, self.cfg = rng, cfg
        self.colors = cfg.get("colors", {})
        seen, self.images = set(), []
        for item in items:
            refs = [(item["cover"], item["id"])] + [(f["image"], f["id"]) for f in item["facts"]]
            for rel, key in refs:
                if rel not in seen and (ROOT / rel).exists():
                    seen.add(rel)
                    self.images.append({"rel": rel, "key": key, "scene": item["scene"], "item": item})
        self.items = items

    def sample(self, n: int, scene: Optional[str] = None) -> list[dict]:
        """n images, all different while the pool lasts, then repeating."""
        pool = [i for i in self.images if scene is None or i["scene"] == scene]
        out = []
        while len(out) < n:
            out += self.rng.sample(pool, min(n - len(out), len(pool)))
        return out

    def bg(self, img: dict) -> str:
        return resolve_color(ROOT / img["rel"], img["key"], self.colors)


# ---------------------------------------------------------------------------------------------
# Styles: each returns {"data": ..., "css": ...} for template/promo/<style>.html

def style_classic(pool: Pool, pc: dict, end: float) -> dict:
    """One title illustration per place, all the same length, each dissolving in over the one before.
    Animals only: no landscapes, and none of [rush] skip (plants, objects)."""
    from .core import place_ids

    skip = set(pool.cfg.get("rush", {}).get("skip", [])) | set(place_ids(pool.cfg).values())
    scenes = sorted({i["scene"] for i in pool.images})
    scenes = pool.rng.sample(scenes, min(pc["places"], len(scenes)))
    length, dissolve = end / len(scenes), pc["dissolve"]
    images = []
    for k, scene in enumerate(scenes):
        titles = [i for i in pool.images if i["scene"] == scene and i["key"] not in skip
                  and i["rel"] == i["item"]["cover"]]
        img = pool.rng.choice(titles)
        start = k * length - (dissolve if k else 0)
        images.append({
            "src": full(img["rel"]), "bg": pool.bg(img),
            "show": anim("show", start, start + dissolve, "both", "ease-in-out") if k else "",
            "drift": anim("drift", start, (k + 1) * length, "both"),
        })
    return {"data": {"images": images}, "css": ""}


def style_grid(pool: Pool, pc: dict, end: float) -> dict:
    """One illustration in the middle, its neighbours peeking in; after a beat the camera slowly pulls back (constant zoom speed,
    eased in and out) to a huge grid of illustrations. The grid is sized so it always covers the screen."""
    tile, gap = 300, 16
    pitch = tile + gap
    hold = 0.6                                   # first image alone on screen
    s0 = 2.7                                     # the first tile ~810 px wide, its neighbours peeking in
    s1 = 0.3                                     # at the end a tile is ~90 px: about 11 x 20 tiles visible
    half_cols = math.ceil(540 / s1 / pitch + 0.5) + 1
    half_rows = math.ceil(960 / s1 / pitch + 0.5) + 1
    cols, rows = 2 * half_cols + 1, 2 * half_rows + 1
    cx, cy = half_cols * pitch + tile / 2, half_rows * pitch + tile / 2

    tiles = []
    for (r, c), img in zip([(r, c) for r in range(rows) for c in range(cols)], pool.sample(rows * cols)):
        ring = max(abs(r - half_rows), abs(c - half_cols))
        # Sharp enough when big on screen: full size in the middle, larger copies for the first rings.
        src = full(img["rel"]) if ring == 0 else thumb(img["rel"], 640 if ring <= 2 else tile)
        tiles.append({"src": src, "x": c * pitch, "y": r * pitch})

    def scale(t: float) -> float:
        if t <= hold:
            return s0
        u = (t - hold) / (end - hold)
        e = u * u * (3 - 2 * u)                  # smoothstep: starts and lands gently
        return math.exp(math.log(s0) + (math.log(s1) - math.log(s0)) * e)

    stops = []
    for j in range(121):
        t = end * j / 120
        stops.append((t / end * 100, f"transform: translate(540px, 960px) scale({scale(t):.5f}) "
                                     f"translate({-cx:.1f}px, {-cy:.1f}px);"))
    return {"data": {"tiles": tiles, "tile": tile, "width": cols * pitch, "height": rows * pitch,
                     "radius": 24, "anim": anim("pullback", 0, end, "both")},
            "css": keyframes("pullback", stops)}


def style_wall(pool: Pool, pc: dict, end: float) -> dict:
    """A tilted wall of tiles; the camera glides diagonally over it at a constant speed, no zoom.
    The wall is built from the camera path, so it always covers the whole screen."""
    tile, pitch = 280, 304
    angle = -10.0                                # wall tilt, degrees
    vx, vy = 170.0, 200.0                        # diagonal glide, px/s in wall coordinates
    scale = 0.9                                  # tiles ~250 px on screen

    def camera(t: float) -> tuple[float, float, float]:
        return vx * t, vy * t, scale

    # Screen corners in wall coordinates over the whole move: the wall must contain all of them.
    rad = math.radians(-angle)
    cos, sin = math.cos(rad), math.sin(rad)
    xs, ys = [], []
    for j in range(201):
        px, py, sc = camera(end * j / 200)
        for sx, sy in ((0, 0), (1080, 0), (0, 1920), (1080, 1920)):
            dx, dy = (sx - 540) / sc, (sy - 960) / sc
            xs.append(px + dx * cos - dy * sin)
            ys.append(py + dx * sin + dy * cos)
    c0, c1 = math.floor(min(xs) / pitch) - 1, math.ceil(max(xs) / pitch) + 1
    r0, r1 = math.floor(min(ys) / pitch) - 1, math.ceil(max(ys) / pitch) + 1
    cells = [(r, c) for r in range(r0, r1) for c in range(c0, c1)]
    tiles = [{"src": thumb(img["rel"], tile), "x": c * pitch, "y": r * pitch}
             for (r, c), img in zip(cells, pool.sample(len(cells)))]

    stops = []
    for j in (0, 1):                             # linear motion: two keyframes are enough
        t = end * j
        x, y, sc = camera(t)
        stops.append((t / end * 100, f"transform: translate(540px, 960px) rotate({angle}deg) scale({sc:.5f}) "
                                     f"translate({-x - tile / 2:.1f}px, {-y - tile / 2:.1f}px);"))
    return {"data": {"tiles": tiles, "tile": tile, "width": 0, "height": 0,
                     "anim": anim("camera", 0, end, "both")},
            "css": keyframes("camera", stops)}


def style_tour(pool: Pool, pc: dict, end: float) -> dict:
    """One stage per place (its landscape, its name, a row of its animals), all the same length."""
    from .render import scene_name

    scenes_cfg = pool.cfg.get("scenes", {})
    scenes = sorted({i["scene"] for i in pool.images})
    scenes = pool.rng.sample(scenes, min(pc["places"], len(scenes)))
    lengths = [end / len(scenes)] * len(scenes)
    glide, drift = pc["tour_glide"], pc["tour_drift"]
    ease = "animation-timing-function: cubic-bezier(.45, 0, .55, 1);"   # starts and lands gently
    by_id = {i["id"]: i for i in pool.items}

    stages, css, t = [], [], 0.0
    for k, scene in enumerate(scenes):
        s, e = t, t + lengths[k]
        t = e
        place = by_id.get((scenes_cfg.get(scene) or {}).get("place", ""))
        landscape = place["cover"] if place else pool.sample(1, scene)[0]["rel"]
        a0 = s - glide if k > 0 else 0.0
        span = e - a0
        stops = []
        if k > 0:
            stops += [(0, f"transform: translateX(1080px); opacity: 1; {ease}"),
                      (glide / span * 100, "transform: translateX(0); opacity: 1;")]
        else:
            stops.append((0, "transform: translateX(0); opacity: 1;"))
        if k < len(scenes) - 1:
            stops += [((span - glide) / span * 100, f"transform: translateX(0); opacity: 1; {ease}"),
                      (100, "transform: translateX(-1080px); opacity: 1;")]
        else:
            stops.append((100, "transform: translateX(0); opacity: 1;"))
        css.append(keyframes(f"stage{k}", stops))
        # The row (cards of 380 px, 34 px apart) drifts left around the middle of the screen.
        n_cards = 4
        width, travel = n_cards * 414 - 34, drift * span
        x0 = (1080 - width + travel) / 2
        css.append(keyframes(f"row{k}", [(0, f"translate: {x0:.1f}px 0;"), (100, f"translate: {x0 - travel:.1f}px 0;")]))
        cards = [thumb(i["rel"], 400) for i in pool.sample(n_cards, scene)]
        stages.append({
            "scene": scene, "start": round(s, 3), "end": round(e, 3),
            "name": scene_name(pool.cfg, scene).upper(),
            "landscape": full(landscape),
            "cards": cards,
            "anim": anim(f"stage{k}", a0, e),
            "kb": anim("kb", a0, e, "both"),
            "name_in": anim("name-in", max(0.0, s - 0.3), max(0.0, s - 0.3) + 0.7, "both", "ease-out"),
            "row": anim(f"row{k}", a0, e, "both"),
        })
    return {"data": {"stages": stages}, "css": "\n".join(css)}


BUILDERS: dict[str, Callable] = {
    "classic": style_classic, "grid": style_grid, "wall": style_wall, "tour": style_tour,
}


# ---------------------------------------------------------------------------------------------

def cta_context(pool: "Pool", pc: dict, values: dict[str, str], at: float, end: float,
                scene: Optional[str] = None) -> dict:
    """The closing card (template/cta.html), shared by the promo and the fact reel: it dissolves in until `at`,
    then its content pops in, over a wall of illustrations (of one place, if given)."""
    stagger = pc["word_stagger"]
    return {
        "at": round(at, 3), "end": round(end, 3), "fade": pc["cta_fade"],
        "tagline": words(pc["tagline"].format(facts=values["facts_count"]), at + 0.35, stagger),
        "features": [{"text": f, "at": round(at + 0.8 + n * 0.1, 3)} for n, f in enumerate(pc["features"])],
        "pill_at": round(at + 0.85 + 0.1 * len(pc["features"]), 3),
        "tiles": [thumb(i["rel"], 260) for i in pool.sample(42, scene)],
    }


def promo_settings(cfg: dict) -> dict:
    return {**DEFAULTS, **cfg.get("promo", {})}


def build_promo_context(cfg: dict, items: list[dict], values: dict[str, str], pc: dict,
                        rng: random.Random, hook: Optional[str] = None, style: Optional[str] = None) -> dict:
    style = style or rng.choice([s for s in pc["styles"] if s in BUILDERS])
    if style not in BUILDERS:
        raise ValueError(f"Unknown promo style: {style} (one of {', '.join(STYLES)})")
    pc = {**DEFAULTS, **STYLE_TIMING.get(style, {}), **cfg.get("promo", {})}
    pool = Pool(items, cfg, rng)
    end = pc["montage_end"]
    montage = BUILDERS[style](pool, pc, end)

    fmt = {"facts": values["facts_count"]}
    hook_text = hook or rng.choice(pc["hooks"])
    pitch_title = pc["pitch_title"].format(**fmt)
    stagger = pc["word_stagger"]
    cta_at = end
    return {
        "promo": {
            "style": style,
            "data": montage["data"],
            "css": montage["css"],
            "montage_end": end,
            "hook": {"words": words(hook_text, pc["hook_at"], stagger), "end": pc["hook_end"]},
            "pitch": {
                "title": words(pitch_title, pc["pitch_at"], stagger),
                "text": pc["pitch_text"].format(**fmt),
                "text_at": round(pc["pitch_at"] + stagger * len(pitch_title.replace("|", "").split()) + 0.15, 3),
                "end": pc["pitch_end"],
            },
            "cta_at": cta_at,
            "duration": round(cta_at + pc["cta_seconds"], 2),
        },
        "cta": cta_context(pool, pc, values, cta_at, round(cta_at + pc["cta_seconds"], 2)),
        "hook_text": re.sub(r"\*|\s\|", "", hook_text),
        "handle": values["handle"],
        "app_name": values["app_name"],
        "facts_count": values["facts_count"],
    }


def make_promo(cfg: dict, items: list[dict], values: dict[str, str], out_dir: Path,
               music: Optional[Path] = None, rng: Optional[random.Random] = None,
               hook: Optional[str] = None, style: Optional[str] = None,
               mix: Optional[str] = None, song: Optional[Path] = None,
               sound: Optional[Path] = None) -> tuple[Path, dict]:
    """mix: ambience, music or music_only (default: [promo] mix; see audio.py). music: the ambience file.
    Returns (video path, context); context["audio"] is the audio plan."""
    rng = rng or random.Random()
    pc = promo_settings(cfg)
    context = build_promo_context(cfg, items, values, pc, rng, hook, style)
    p = context["promo"]
    duration = p["duration"]

    # Soundtrack: one song and/or random ambience for every style (tour too), and an animal sound
    # when the montage stops and the app appears.
    plan = audio.plan(cfg, mix or audio.configured_mix(cfg, "promo"), duration, rng, bed=music, song=song)
    sound = sound or audio.random_sound(cfg, rng)
    soundtrack = audio.build_soundtrack(cfg, out_dir / "soundtrack.wav", duration, plan.beds,
                                        [(sound, p["montage_end"] - 0.05)] if sound else [])
    context["audio"] = plan
    print(f"Style: {p['style']} | hook: {context['hook_text']} | audio: {plan.mix} ({plan.describe()}) | "
          f"sound: {sound.name if sound else 'none'}")
    video = capture_video("promo.html", context, duration, out_dir, soundtrack, 1.0, cover_at=1.2)
    return video, context
