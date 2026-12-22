"""Configuration, data and state helpers (standard library only)."""

from __future__ import annotations

import json
import random
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Collection, Optional
from zoneinfo import ZoneInfo

try:
    import tomllib
except ImportError:  # Python < 3.11
    import tomli as tomllib

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.toml"
ITEMS_PATH = ROOT / "data" / "items.json"
QUESTIONS_PATH = ROOT / "data" / "questions.json"              # question reels: question, answer, detail
COVER_QUESTIONS_PATH = ROOT / "data" / "cover_questions.json"  # carousel covers: question only
STATE_PATH = ROOT / "state" / "posted.json"
OUT_DIR = ROOT / "out"

WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def load_config() -> dict:
    with CONFIG_PATH.open("rb") as fh:
        return tomllib.load(fh)


def load_items() -> list[dict]:
    return json.loads(ITEMS_PATH.read_text(encoding="utf-8"))


def load_state() -> dict:
    if STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    return {"cycle": 1, "posts": []}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# --- Scheduling ---------------------------------------------------------------


KINDS = ("carousel", "animal", "mix", "habitat", "reel", "question", "promo", "rush")
VIDEO_KINDS = ("reel", "question", "promo", "rush")


def week_plan(cfg: dict) -> dict[str, str]:
    """{day: kind of post} from [schedule] week; without it, a random carousel on each of [schedule] days."""
    sched = cfg["schedule"]
    week = sched.get("week")
    if week:
        plan = {d.lower()[:3]: str(k).lower() for d, k in week.items()}
        bad = {k for k in plan.values() if k not in KINDS}
        if bad:
            raise RuntimeError(f"Unknown post kind in [schedule] week: {', '.join(bad)} (one of {', '.join(KINDS)})")
        return plan
    return {d.lower()[:3]: "carousel" for d in sched.get("days", WEEKDAYS)}


def dated_posts(cfg: dict) -> dict[str, dict]:
    """{slot id: {"kind", "style", "hook"}} from [schedule.dates]: posts of a given day and time, on top of the
    week's; at the week's own time they take its place. style and hook (optional) are the promo's."""
    posts = {}
    for slot, post in cfg["schedule"].get("dates", {}).items():
        post = {"kind": post} if isinstance(post, str) else dict(post)
        if post.get("kind") not in KINDS:
            raise RuntimeError(f"Unknown post kind in [schedule.dates] {slot}: {post.get('kind')} (one of {', '.join(KINDS)})")
        posts[datetime.strptime(slot, "%Y-%m-%dT%H:%M").strftime("%Y-%m-%dT%H:%M")] = post
    return posts


def due_slot(cfg: dict, state: dict, now: Optional[datetime] = None) -> Optional[str]:
    """Return the id of the slot to publish now (e.g. '2026-12-13T15:00'), or None."""
    sched = cfg["schedule"]
    tz = ZoneInfo(sched.get("timezone", "Europe/Rome"))
    local_now = (now or datetime.now(tz)).astimezone(tz)
    max_delay = timedelta(hours=float(sched.get("max_delay_hours", 4)))
    days, dated = set(week_plan(cfg)), dated_posts(cfg)
    posted = {p["slot"] for p in state.get("posts", [])}

    candidates = []
    for offset in (0, -1):  # yesterday too, for late slots crossing midnight
        day: date = local_now.date() + timedelta(days=offset)
        times = set(sched.get("times", [])) if WEEKDAYS[day.weekday()] in days else set()
        times |= {slot[11:] for slot in dated if slot[:10] == day.isoformat()}
        for hhmm in times:
            hour, minute = (int(x) for x in hhmm.split(":"))
            slot_dt = datetime.combine(day, time(hour, minute), tz)
            slot_id = slot_dt.strftime("%Y-%m-%dT%H:%M")
            if slot_dt <= local_now < slot_dt + max_delay and slot_id not in posted:
                candidates.append((slot_dt, slot_id))
    return max(candidates)[1] if candidates else None


def slot_kind(cfg: dict, slot: str) -> str:
    """The kind of post planned for a slot id ('2026-12-13T19:00'): its own in [schedule.dates],
    or its day's in [schedule] week."""
    dated = dated_posts(cfg)
    if slot in dated:
        return dated[slot]["kind"]
    day = WEEKDAYS[datetime.strptime(slot[:10], "%Y-%m-%d").weekday()]
    return week_plan(cfg).get(day, "carousel")


def posts_of(state: dict, video: bool) -> dict:
    """The state with only carousel posts (video=False) or only reel/promo posts (video=True):
    carousels and reels pick their facts independently, so a reel never uses up a carousel's facts."""
    posts = [p for p in state.get("posts", []) if (p.get("format") in VIDEO_KINDS) == video]
    return {**state, "posts": posts}


# --- Post selection ------------------------------------------------------------
#
# A post is a list of entries (item + one of its facts) shown in a given format:
#   animal   one animal/plant: its cover + N of its facts
#   mix      N items from N different scenes, one fact each
#   habitat  N items from one scene, one fact each; the scene's place illustration as cover
#
# Facts are published in rounds: a fact is "fresh" until it has been posted as many times as
# the least posted fact. No fact is repeated until every fact has been posted once (one round).
# To keep whole animals available for "animal" posts, "animal" prefers items whose facts are all
# fresh, while "mix" and "habitat" prefer items that already have some facts used (leftovers).
#
# The cover asks a question about one of the facts (cover_questions), and that fact, the answer, comes first.
# Only when no fresh fact has a question the cover is the plain one, with the title.

FORMATS = ("animal", "mix", "habitat")


@dataclass
class Entry:
    item: dict
    fact: dict


@dataclass
class Post:
    format: str
    entries: list[Entry]
    cycle: int
    cover_item: Optional[dict] = None  # animal: the item, habitat: the scene's place, mix: None
    scene: Optional[str] = None  # habitat only
    question: Optional[str] = None  # the cover's question, answered by the first entry

    @property
    def items(self) -> list[dict]:
        return list({e.item["id"]: e.item for e in self.entries}.values())


def eligible_items(items: list[dict], cfg: dict) -> list[dict]:
    """Items publishable in the configured language, scenes and exclusions (facts filtered too)."""
    content = cfg.get("content", {})
    lang = content.get("language", "en")
    scenes = {s.lower() for s in content.get("scenes", [])}
    exclude = set(content.get("exclude", []))

    out = []
    for item in items:
        if item["id"] in exclude or lang not in item["title"]:
            continue
        if scenes and item["scene"].lower() not in scenes:
            continue
        facts = [f for f in item["facts"] if lang in f["text"] and f["id"] not in exclude]
        if facts:
            out.append({**item, "facts": facts})
    return out


def animals_only(items: list[dict], cfg: dict) -> list[dict]:
    """Without plants, objects and places: [rush] skip and the places of [scenes.*]."""
    skip = set(cfg.get("rush", {}).get("skip", [])) | set(place_ids(cfg).values())
    return [i for i in items if i["id"] not in skip]


def cover_questions(cfg: dict) -> dict[str, str]:
    """{fact id: question for a carousel cover}: first the ones written for the covers, then the question
    reels', so that a carousel asks what a reel has already asked only when the others are used up."""
    lang = cfg.get("content", {}).get("language", "en")
    covers = json.loads(COVER_QUESTIONS_PATH.read_text(encoding="utf-8")).get(lang, {})
    reels = json.loads(QUESTIONS_PATH.read_text(encoding="utf-8")).get(lang, {})
    return {**covers, **{f: q["question"] for f, q in reels.items() if f not in covers}}


def facts_per_post(cfg: dict) -> int:
    # Instagram carousels have 2 to 10 slides: cover + facts + closing slide.
    return max(1, min(8, int(cfg.get("content", {}).get("facts_per_post", 3))))


def place_ids(cfg: dict) -> dict[str, str]:
    """{scene (lowercase): id of the item that illustrates the whole scene}."""
    return {k.lower(): v["place"] for k, v in cfg.get("scenes", {}).items() if v.get("place")}


def recent_items(posts: list[dict], cfg: dict) -> set[str]:
    n = int(cfg.get("content", {}).get("avoid_recent_items", 0))
    return {i for p in posts[-n:] for i in p.get("item_ids", [])} if n > 0 else set()


def last_scenes(posts: list[dict], cfg: dict) -> set[str]:
    n = int(cfg.get("content", {}).get("avoid_same_scene_posts", 0))
    return {i.split("/")[0] for p in posts[-n:] for i in p.get("item_ids", [])} if n > 0 else set()


def choose_format(cfg: dict, rng: random.Random) -> str:
    """Random format, weighted by [formats.<name>] weight in config.toml."""
    fmt_cfg = cfg.get("formats", {})
    weights = {f: float(fmt_cfg.get(f, {}).get("weight", 1)) for f in FORMATS}
    names = [f for f in FORMATS if weights[f] > 0]
    if not names:
        raise RuntimeError("Every format has weight 0 in config.toml")
    return rng.choices(names, weights=[weights[f] for f in names])[0]


class Freshness:
    """How often each fact has been posted, and which ones are still fresh in this round."""

    def __init__(self, eligible: list[dict], state: dict, cfg: dict):
        posts = state.get("posts", [])
        self.counts = Counter(fid for p in posts for fid in p.get("fact_ids", []))
        ids = [f["id"] for i in eligible for f in i["facts"]]
        self.level = min((self.counts[f] for f in ids), default=0)
        if self.level > 0 and not cfg.get("content", {}).get("restart_when_exhausted", True):
            raise RuntimeError("All facts have been published and restart_when_exhausted is false")
        self.round = self.level + 1

    def fresh(self, item: dict) -> list[dict]:
        return [f for f in item["facts"] if self.counts[f["id"]] <= self.level]

    def n_fresh(self, item: dict) -> int:
        return len(self.fresh(item))

    def best_facts(self, item: dict, n: int) -> list[dict]:
        """The n least posted facts of the item (ties: app order), returned in app order."""
        chosen = sorted(item["facts"], key=lambda f: (self.counts[f["id"]], f["index"]))[:n]
        return sorted(chosen, key=lambda f: f["index"])

    def one_fact(self, item: dict, rng: random.Random, keep: Collection[str] = ()) -> dict:
        """A random fresh fact; those in keep (they have a cover question of their own) only if there is no other."""
        fresh = self.fresh(item)
        return rng.choice([f for f in fresh if f["id"] not in keep] or fresh or item["facts"])


def _reel_questions(cfg: dict) -> set[str]:
    lang = cfg.get("content", {}).get("language", "en")
    return set(json.loads(QUESTIONS_PATH.read_text(encoding="utf-8")).get(lang, {}))


def _question_fact(item: dict, fresh: Freshness, questions: list[str]) -> Optional[dict]:
    """The item's fresh fact with a cover question, if any."""
    return next((f for f in fresh.fresh(item) if f["id"] in questions), None)


# animal --------------------------------------------------------------------


def animal_post(item: dict, cfg: dict, state: dict, fresh: Optional[Freshness] = None) -> Post:
    fresh = fresh or Freshness([item], state, {})
    n, questions = facts_per_post(cfg), cover_questions(cfg)
    asked = sorted((f for f in item["facts"] if f["id"] in questions), key=lambda f: fresh.counts[f["id"]])[:1]
    others = {**item, "facts": [f for f in item["facts"] if f not in asked]}
    facts = asked + fresh.best_facts(others, n - len(asked))
    return Post(format="animal", entries=[Entry(item, f) for f in facts], cycle=fresh.round, cover_item=item,
                question=questions[asked[0]["id"]] if asked else None)


def pick_animal(eligible: list[dict], cfg: dict, state: dict, fresh: Freshness, rng: random.Random) -> Post:
    """An item with as many fresh facts as the post needs, avoiding the scene of the last post(s)."""
    n = facts_per_post(cfg)
    questions = list(cover_questions(cfg))
    asked = [i for i in eligible if _question_fact(i, fresh, questions)]
    full = [i for i in asked if fresh.n_fresh(i) >= n]
    reels = _reel_questions(cfg)
    not_in_reels = [i for i in full if _question_fact(i, fresh, questions)["id"] not in reels]
    eligible = not_in_reels or full or asked or eligible
    score = {i["id"]: min(fresh.n_fresh(i), n) for i in eligible}
    top = max(score.values())
    pool = [i for i in eligible if score[i["id"]] == top]
    # Among equally good items, prefer whole ones (all facts fresh): leftovers go to mix/habitat.
    whole = [i for i in pool if fresh.n_fresh(i) == len(i["facts"])]
    pool = whole or pool
    avoid = last_scenes(state.get("posts", []), cfg)
    pool = [i for i in pool if i["scene"].lower() not in avoid] or pool
    item = rng.choice(pool)
    return animal_post(item, cfg, state, fresh)


# mix and habitat -----------------------------------------------------------


def _ranked(eligible: list[dict], cfg: dict, state: dict, fresh: Freshness, rng: random.Random) -> list[dict]:
    """Items for mix/habitat, best first: not scene places (they are habitat covers); with fresh facts;
    not posted recently; fewest fresh facts (finishes partly used animals); random among ties."""
    places = set(place_ids(cfg).values())
    items = [i for i in eligible if i["id"] not in places] or eligible
    recent = recent_items(state.get("posts", []), cfg)

    def key(item: dict) -> tuple:
        nf = fresh.n_fresh(item)
        return (nf == 0, item["id"] in recent, nf if nf else 99, rng.random())

    return sorted(items, key=key)


def _good(item: dict, state: dict, cfg: dict, fresh: Freshness) -> bool:
    return fresh.n_fresh(item) > 0 and item["id"] not in recent_items(state.get("posts", []), cfg)


def _lead(ranked: list[dict], cfg: dict, state: dict, fresh: Freshness) -> Optional[Entry]:
    """The animal of the cover's question: not posted recently, in the order of cover_questions' two groups
    (the covers' own first), then the best ranked."""
    questions = cover_questions(cfg)
    reels = _reel_questions(cfg)
    recent = recent_items(state.get("posts", []), cfg)
    found = [Entry(i, f) for i in ranked for f in [_question_fact(i, fresh, list(questions))] if f]
    return min(found, key=lambda e: (e.item["id"] in recent, e.fact["id"] in reels), default=None)


def pick_mix(eligible: list[dict], cfg: dict, state: dict, fresh: Freshness, rng: random.Random,
             n: Optional[int] = None) -> Post:
    """N items from N different scenes (fewer scenes than N: some repeat), one fresh fact each."""
    n = n or facts_per_post(cfg)
    ranked = _ranked(eligible, cfg, state, fresh, rng)
    lead = _lead(ranked, cfg, state, fresh)
    by_scene: dict[str, list[dict]] = {}
    for item in ranked:
        if not (lead and item["scene"] == lead.item["scene"]):
            by_scene.setdefault(item["scene"], []).append(item)
    # Scenes whose best item is a good one first, random otherwise.
    scenes = sorted(by_scene, key=lambda sc: (not _good(by_scene[sc][0], state, cfg, fresh), rng.random()))
    chosen: list[dict] = []
    if lead:
        n -= 1
    while len(chosen) < n and any(by_scene.values()):
        for scene in scenes:
            if len(chosen) < n and by_scene[scene]:
                chosen.append(by_scene[scene].pop(0))
    entries = ([lead] if lead else []) + [Entry(i, fresh.one_fact(i, rng, cover_questions(cfg))) for i in chosen]
    return Post(format="mix", entries=entries, cycle=fresh.round,
                question=cover_questions(cfg)[lead.fact["id"]] if lead else None)


def pick_habitat(eligible: list[dict], all_items: list[dict], cfg: dict, state: dict, fresh: Freshness,
                 rng: random.Random, scene: Optional[str] = None) -> Post:
    """N items of one scene, one fresh fact each, avoiding the scene of the last post(s)."""
    n = facts_per_post(cfg)
    by_scene: dict[str, list[dict]] = {}
    for item in _ranked(eligible, cfg, state, fresh, rng):
        by_scene.setdefault(item["scene"], []).append(item)
    if scene:
        by_scene = {k: v for k, v in by_scene.items() if k.lower() == scene.lower()}
        if not by_scene:
            raise RuntimeError(f"Scene not found or not eligible: {scene}")
    avoid = last_scenes(state.get("posts", []), cfg)
    good = {sc: sum(_good(i, state, cfg, fresh) for i in items) for sc, items in by_scene.items()}
    with_fresh = {sc: sum(fresh.n_fresh(i) > 0 for i in items) for sc, items in by_scene.items()}
    options = ([sc for sc in by_scene if good[sc] >= n] or [sc for sc in by_scene if with_fresh[sc] >= n]
               or [sc for sc in by_scene if with_fresh[sc] > 0] or list(by_scene))
    options = [sc for sc in options if sc.lower() not in avoid] or options
    chosen_scene = rng.choice(sorted(options))
    ranked = by_scene[chosen_scene]
    lead = _lead(ranked, cfg, state, fresh)
    chosen = [i for i in ranked if not lead or i["id"] != lead.item["id"]][: n - 1 if lead else n]
    place_id = place_ids(cfg).get(chosen_scene.lower())
    place = next((i for i in all_items if i["id"] == place_id), None)
    entries = ([lead] if lead else []) + [Entry(i, fresh.one_fact(i, rng, cover_questions(cfg))) for i in chosen]
    return Post(format="habitat", entries=entries, cycle=fresh.round, cover_item=place or entries[0].item,
                scene=chosen_scene, question=cover_questions(cfg)[lead.fact["id"]] if lead else None)


def pick_post(items: list[dict], cfg: dict, state: dict, fmt: Optional[str] = None,
              scene: Optional[str] = None, rng: Optional[random.Random] = None) -> Post:
    rng = rng or random.Random()
    eligible = animals_only(eligible_items(items, cfg), cfg)
    if not eligible:
        raise RuntimeError("No eligible items: check [content] in config.toml")
    fresh = Freshness(eligible, state, cfg)
    fmt = fmt or choose_format(cfg, rng)
    if fmt == "animal":
        return pick_animal(eligible, cfg, state, fresh, rng)
    if fmt == "mix":
        return pick_mix(eligible, cfg, state, fresh, rng)
    if fmt == "habitat":
        return pick_habitat(eligible, items, cfg, state, fresh, rng, scene)
    raise RuntimeError(f"Unknown format: {fmt} (available: {', '.join(FORMATS)})")
