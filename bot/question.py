"""Question reel: one animal, a question about something people think they know, and the answer.
About 9 seconds, vertical 1080x1920 mp4.

Questions: data/questions.json, {"en": {fact id: {"question", "answer", "detail"}}}, written from that fact;
*word* = highlighted, | = line break. The calendar publishes them in the order of the file, and repeats one only
when all have been out. The question goes over the animal's main illustration, the answer over the fact's own.
They are cropped to a vertical video: question_focus and answer_focus (optional) say what to keep, 0 = left end,
50 = middle, 100 = right end. No animal sound: there is not one for every animal, and another's would be wrong.
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Optional

from . import audio
from .colors import resolve_color
from .core import ROOT, Entry, Post
from .reel import capture_video
from .render import build_hashtags, title_of

QUESTIONS = ROOT / "data" / "questions.json"
WORDS_PER_SECOND = 2.6   # reading pace, as in the fact reel
THINK_SECONDS = 0.9      # after reading the question, to guess
SLIDE = 0.5              # the answer's illustration swiping in


def load_questions(cfg: dict) -> dict[str, dict]:
    lang = cfg.get("content", {}).get("language", "en")
    return json.loads(QUESTIONS.read_text(encoding="utf-8")).get(lang, {})


def plain(text: str) -> str:
    return " ".join(text.replace("*", "").replace("|", " ").split())


def reading_time(text: str) -> float:
    return len(plain(text).split()) / WORDS_PER_SECOND


def question_post(fact_id: str, items: list[dict]) -> Post:
    for item in items:
        for fact in item["facts"]:
            if fact["id"] == fact_id:
                return Post(format="question", entries=[Entry(item, fact)], cycle=1)
    raise ValueError(f"No fact {fact_id}")


def next_question(cfg: dict, posts: list[dict], items: list[dict]) -> str:
    """The fact id of the next question: the first of the file not posted yet, else the one posted longest ago.
    items: the publishable ones (questions about anything else are left out)."""
    allowed = {f["id"] for i in items for f in i["facts"]}
    questions = [q for q in load_questions(cfg) if q in allowed]
    if not questions:
        raise RuntimeError("No question to publish in data/questions.json")
    last = {f: n for n, p in enumerate(posts) if p.get("format") == "question" for f in p.get("fact_ids", [])}
    return min(questions, key=lambda q: last.get(q, -1))


def question_context(post: Post, cfg: dict, values: dict[str, str]) -> dict:
    from .promo import words

    item, fact = post.entries[0].item, post.entries[0].fact
    texts = load_questions(cfg)[fact["id"]]
    reveal = round(max(2.8, reading_time(texts["question"]) + THINK_SECONDS), 2)
    answer = reveal + 0.3
    detail = round(answer + 0.9, 2)
    sign = round(detail + 0.3 + reading_time(texts["detail"]), 2)
    duration = round(sign + 2.3, 2)
    images = [ROOT / item["cover"], ROOT / fact["image"]]
    colors = cfg.get("colors", {})
    return {"q": {
        "question": words(texts["question"], 0, 0), "answer": words(texts["answer"], answer, 0.07),
        "detail": texts["detail"], "detail_at": detail, "sign_at": sign,
        "images": [i.resolve().as_uri() for i in images],
        "bgs": [resolve_color(images[0], item["id"], colors), resolve_color(images[1], fact["id"], colors)],
        "focus": [texts.get("question_focus", 50), texts.get("answer_focus", 50)],
        "reveal_at": reveal, "slide": SLIDE, "duration": duration,
    }, "app_name": values["app_name"], "facts_count": values["facts_count"]}


def make_question(post: Post, cfg: dict, values: dict[str, str], out_dir: Path, rng: Optional[random.Random] = None,
                  mix: Optional[str] = None, song: Optional[Path] = None) -> tuple[Path, audio.Plan]:
    rng = rng or random.Random()
    item = post.entries[0].item
    context = question_context(post, cfg, values)
    duration = context["q"]["duration"]
    plan = audio.plan(cfg, mix or "music", duration, rng, bed=audio.bed_for(cfg, item["scene"], rng), song=song)
    soundtrack = audio.build_soundtrack(cfg, out_dir / "soundtrack.wav", duration, plan.beds, [])
    print(f"Question: {plain(load_questions(cfg)[post.entries[0].fact['id']]['question'])} | {title_of(item, cfg)} | audio: {plan.mix} ({plan.describe()})")
    return capture_video("question.html", context, duration, out_dir, soundtrack, 1.0, cover_at=1.0), plan


def question_caption(post: Post, cfg: dict, values: dict[str, str]) -> str:
    fact = post.entries[0].fact
    template = (ROOT / "template" / "captions" / "question.txt").read_text(encoding="utf-8")
    lang = cfg.get("content", {}).get("language", "en")
    return template.format(question=plain(load_questions(cfg)[fact["id"]]["question"]), answer=fact["text"][lang],
                           app_name=values["app_name"], facts_count=values["facts_count"],
                           hashtags=" ".join(build_hashtags(post, cfg))).strip()
