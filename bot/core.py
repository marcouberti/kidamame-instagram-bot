"""Configuration, data and state helpers (standard library only)."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

try:
    import tomllib
except ImportError:  # Python < 3.11
    import tomli as tomllib

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.toml"
FACTS_PATH = ROOT / "data" / "facts.json"
STATE_PATH = ROOT / "state" / "posted.json"
OUT_DIR = ROOT / "out"

WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def load_config() -> dict:
    with CONFIG_PATH.open("rb") as fh:
        return tomllib.load(fh)


def load_facts() -> list[dict]:
    return json.loads(FACTS_PATH.read_text(encoding="utf-8"))


def load_state() -> dict:
    if STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    return {"cycle": 1, "posts": []}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# --- Scheduling ---------------------------------------------------------------


def due_slot(cfg: dict, state: dict, now: Optional[datetime] = None) -> Optional[str]:
    """Return the id of the slot to publish now (e.g. '2026-12-13T15:00'), or None."""
    sched = cfg["schedule"]
    tz = ZoneInfo(sched.get("timezone", "Europe/Rome"))
    local_now = (now or datetime.now(tz)).astimezone(tz)
    max_delay = timedelta(hours=float(sched.get("max_delay_hours", 4)))
    days = {d.lower()[:3] for d in sched.get("days", WEEKDAYS)}
    posted = {p["slot"] for p in state.get("posts", [])}

    candidates = []
    for offset in (0, -1):  # yesterday too, for late slots crossing midnight
        day: date = local_now.date() + timedelta(days=offset)
        if WEEKDAYS[day.weekday()] not in days:
            continue
        for hhmm in sched.get("times", []):
            hour, minute = (int(x) for x in hhmm.split(":"))
            slot_dt = datetime.combine(day, time(hour, minute), tz)
            slot_id = slot_dt.strftime("%Y-%m-%dT%H:%M")
            if slot_dt <= local_now < slot_dt + max_delay and slot_id not in posted:
                candidates.append((slot_dt, slot_id))
    return max(candidates)[1] if candidates else None


# --- Fact selection -----------------------------------------------------------


def item_key(fact_id: str) -> str:
    return fact_id.rsplit("/", 1)[0]


@dataclass
class Pick:
    fact: dict
    cycle: int


def pick_fact(facts: list[dict], cfg: dict, state: dict, rng: Optional[random.Random] = None) -> Pick:
    rng = rng or random.Random()
    content = cfg.get("content", {})
    lang = content.get("language", "en")
    scenes = {s.lower() for s in content.get("scenes", [])}
    exclude = set(content.get("exclude", []))

    eligible = [
        f
        for f in facts
        if lang in f["text"]
        and lang in f["title"]
        and f["id"] not in exclude
        and (not scenes or f["scene"].lower() in scenes)
    ]
    if not eligible:
        raise RuntimeError("No eligible facts: check [content] in config.toml")

    posts = state.get("posts", [])
    cycle = int(state.get("cycle", 1))
    used = {p["fact_id"] for p in posts if p.get("cycle", 1) == cycle}
    pool = [f for f in eligible if f["id"] not in used]
    if not pool:
        if not content.get("restart_when_exhausted", True):
            raise RuntimeError("All facts have been published and restart_when_exhausted is false")
        cycle += 1
        pool = eligible

    recent_n = int(content.get("avoid_same_item_posts", 0))
    recent_items = {item_key(p["fact_id"]) for p in posts[-recent_n:]} if recent_n > 0 else set()
    varied = [f for f in pool if item_key(f["id"]) not in recent_items]
    return Pick(fact=rng.choice(varied or pool), cycle=cycle)
