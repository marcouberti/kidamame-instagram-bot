"""Command line entry point: python -m bot <command>.

Commands:
  due [--force] [--kind K]     Is a post due now, and of which kind ([schedule] week)?
                               Writes due/slot/kind to $GITHUB_OUTPUT.
  prepare [--slot S] [--format F] [--item ID] [--scene S] [--style S]
                               Pick a post and its animals/plants, render it + caption into out/:
                               carousel (random format), animal, mix, habitat = slides, with a question on the cover; reel, question, promo, rush = video.
                               Without --slot it is a local preview (state untouched).
  publish [--base-url URL] [--to auto|both|instagram|facebook] [--dry-run]
                               Publish out/ to Instagram and the Facebook Page, record it in state/posted.json.
                               Dry run: checks the tokens; for a reel Instagram also processes the video.
  reel [--items IDS] [--facts T] [--song S] [--sound S] [--mix M] [--images fact|cover] [--seed N]
                               Render 3 animals, one short fact each, as a vertical video into out/reel/.
  promo [--style S] [--hook TEXT] [--music F] [--seed N]
                               Render the app teaser reel (hook, montage, closing card) into out/promo/.
  question [FACT] [--song S] [--seed N]
                               Render a question about one animal and its answer, into out/question/
                               (default: the next one of data/questions.json).
  rush [--items IDS] [--count N] [--song S] [--sound S] [--mix M] [--seed N]
                               Render the fact reel with ~7 animals, gently picking up the pace, into out/rush/.
  refresh-token                Print a refreshed long-lived token (reads IG_ACCESS_TOKEN).
  check-token                  Check IG_ACCESS_TOKEN: length, prefix and the account it publishes to.
  check-fb-token               Check FB_PAGE_TOKEN: a Page token, its Page, permissions and expiry.
  merge-state FILE             Add to state/posted.json the posts of FILE it does not have yet (by slot).
  linkedin [NAME]               Render the LinkedIn carousel data/linkedin/NAME.toml into out/linkedin/NAME/
                               (slides, carousel.pdf, caption.txt), to post by hand.
                               Without NAME: list the carousels.
  archive [--dry-run]          Save the published post of out/ as a GitHub release (video or slides + captions),
                               keeping the newest [archive] keep. Needs gh and GH_TOKEN.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
import urllib.request
from datetime import datetime, timezone
from typing import Optional

from . import core
from .instagram import Instagram, InstagramError, describe_token, refresh_token, token_kind

# The rendering modules (Pillow, Jinja2, Playwright) are imported inside the commands that need them:
# `due` and `refresh-token` run in the workflows before the dependencies are installed.


def make_client(token: str, cfg: dict) -> Instagram:
    ig = cfg.get("instagram", {})
    return Instagram(token, ig.get("api_version", "v27.0"), ig.get("account"))


def set_output(**values: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            for key, value in values.items():
                fh.write(f"{key}={value}\n")


def cmd_due(args: argparse.Namespace) -> int:
    cfg, state = core.load_config(), core.load_state()
    slot = f"manual-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}" if args.force else core.due_slot(cfg, state)
    kind = (args.kind or "").strip().lower()
    if kind in ("", "auto"):
        kind = core.slot_kind(cfg, slot) if slot and not args.force else "carousel"
    print(f"Due slot: {slot} ({kind})" if slot else "Nothing to publish now.")
    set_output(due="true" if slot else "false", slot=slot or "", kind=kind if slot else "")
    return 0


def cmd_prepare(args: argparse.Namespace) -> int:
    from .render import build_caption, build_values, render_carousel

    cfg, state, items = core.load_config(), core.load_state(), core.load_items()
    fmt = None if args.format in (None, "carousel") else args.format
    out = core.OUT_DIR
    if args.style:
        from .promo import BUILDERS

        if fmt != "promo" or args.style not in BUILDERS:
            print(f"--style works only with the promo format: one of {', '.join(BUILDERS)}", file=sys.stderr)
            return 1
    if fmt in core.VIDEO_KINDS:
        if args.item or args.scene:
            print("--item and --scene work only with carousels", file=sys.stderr)
            return 1
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True)
        planned = core.dated_posts(cfg).get(args.slot or "", {})  # a promo of a given date has its own style and hook
        if planned.get("kind") != fmt:
            planned = {}
        record = prepare_video(fmt, cfg, state, items, out, args.style or planned.get("style"), planned.get("hook"))
        return finish_prepare(record, args, out)

    state = core.posts_of(state, video=False)  # carousels pick their facts ignoring reels
    if args.item:
        if fmt not in (None, "animal"):
            print("--item works only with the animal format", file=sys.stderr)
            return 1
        item_id = args.item.strip().lower()
        item = next((i for i in core.eligible_items(items, cfg) if i["id"] == item_id), None)
        if not item:
            print(f"Item not found or not eligible: {args.item}", file=sys.stderr)
            return 1
        post = core.animal_post(item, cfg, state, core.Freshness(core.eligible_items(items, cfg), state, cfg))
    else:
        if args.scene:
            if fmt not in (None, "habitat"):
                print("--scene works only with the habitat format", file=sys.stderr)
                return 1
            fmt = "habitat"
        post = core.pick_post(items, cfg, state, fmt=fmt, scene=args.scene)

    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)

    facts_count = sum(len(i["facts"]) for i in items)
    values = build_values(post, cfg, facts_count)
    caption = build_caption(post, cfg, values)
    slides = render_carousel(post, cfg, values, out)
    story = None
    if stories_wanted(cfg):
        from .story import make_story_image

        story = make_story_image(out / slides[0], out / "story.jpg").name

    record = {
        "format": post.format,
        "item_ids": [i["id"] for i in post.items],
        "fact_ids": [e.fact["id"] for e in post.entries],
        "cycle": post.cycle,
        "slides": slides,
        "caption": caption,
        **({"story": story} if story else {}),
    }
    return finish_prepare(record, args, out)


def save_captions(caption: str, cfg: dict, out) -> None:
    """caption.txt (Instagram, TikTok: "Link in bio") and, if Facebook is on, caption_facebook.txt (the link)."""
    (out / "caption.txt").write_text(caption + "\n", encoding="utf-8")
    if cfg.get("facebook", {}).get("enabled", True):
        from .render import facebook_caption

        (out / "caption_facebook.txt").write_text(facebook_caption(caption, cfg) + "\n", encoding="utf-8")


def finish_prepare(record: dict, args: argparse.Namespace, out) -> int:
    record = {"slot": args.slot or "preview", **record}
    (out / "post.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    save_captions(record["caption"], core.load_config(), out)
    media = record.get("video") or f"{len(record['slides'])} slides"
    print(f"Format: {record['format']} | facts: {', '.join(record['fact_ids']) or '-'} | {media} | output: {out}")
    print("-" * 60)
    print(record["caption"])
    print("-" * 60)
    return 0


def least_recent(options: list[str], used: list[str], rng) -> str:
    """The option used longest ago (never used first); random among ties."""
    last = {o: -1 for o in options}
    for n, u in enumerate(used):
        if u in last:
            last[u] = n
    return min(options, key=lambda o: (last[o], rng.random()))


def stories_wanted(cfg: dict, platform: str = "") -> bool:
    """[stories]: every post is also published as a story (on Instagram and/or Facebook)."""
    st = cfg.get("stories", {})
    if platform:
        return bool(st.get(platform, True))
    return bool(st.get("instagram", True) or st.get("facebook", True))


def video_mix(cfg: dict, kind: str, reels: dict, rng) -> str:
    """The audio mix of the next reel or promo: [reel] mix / [promo] mix; alternate = ambience and
    music in turn (the one this kind used least recently)."""
    from .audio import configured_mix

    mix = configured_mix(cfg, kind)
    if mix != "alternate":
        return mix
    used = [p.get("audio") for p in reels["posts"] if p.get("format") == kind]
    return least_recent(["ambience", "music"], used, rng)


def prepare_video(kind: str, cfg: dict, state: dict, items: list[dict], out,
                  style: Optional[str] = None, hook: Optional[str] = None) -> dict:
    """Render a reel (3 animals, one short fact each), a question reel, the promo reel or a rush reel (~7 animals,
    gently picking up the pace) into out/ (reel.mp4, cover.jpg). style, hook: the promo's (default: the next in turn)."""
    import random

    from .promo import BUILDERS, make_promo, promo_settings
    from .reel import make_reel, reel_post
    from .render import build_caption, build_values

    rng = random.Random()
    eligible = core.eligible_items(items, cfg)
    facts_count = sum(len(i["facts"]) for i in items)
    reels = core.posts_of(state, video=True)
    if kind == "reel":
        mine = {**reels, "posts": [p for p in reels["posts"] if p.get("format") == "reel"]}
        post = reel_post(eligible, cfg, mine, core.Freshness(eligible, mine, cfg), rng)
        values = build_values(post, cfg, facts_count)
        _, plan = make_reel(post, cfg, values, out, eligible, rng=rng, mix=video_mix(cfg, kind, reels, rng))
        extra = {}
        caption = build_caption(post, cfg, values)
        item_ids, fact_ids, cycle = [i["id"] for i in post.items], [e.fact["id"] for e in post.entries], post.cycle
    elif kind == "question":
        from .question import make_question, next_question, question_caption, question_post

        post = question_post(next_question(cfg, reels["posts"], eligible), eligible)
        values = build_values(post, cfg, facts_count)
        _, plan = make_question(post, cfg, values, out, rng=rng)
        extra = {}
        caption = question_caption(post, cfg, values)
        item_ids, fact_ids, cycle = [i["id"] for i in post.items], [e.fact["id"] for e in post.entries], state.get("cycle", 1)
    elif kind == "rush":
        from .rush import make_rush, rush_post

        post = rush_post(eligible, cfg, reels["posts"], rng)
        values = build_values(post, cfg, facts_count)
        _, plan = make_rush(post, cfg, values, out, eligible, rng=rng, mix=video_mix(cfg, kind, reels, rng))
        extra = {}
        caption = rush_caption(post, cfg, values)
        item_ids, fact_ids, cycle = [i["id"] for i in post.items], [e.fact["id"] for e in post.entries], state.get("cycle", 1)
    else:
        promos = [p for p in reels["posts"] if p.get("format") == "promo"]
        pc = promo_settings(cfg)
        style = style or least_recent([s for s in pc["styles"] if s in BUILDERS], [p.get("style") for p in promos], rng)
        hook = hook or least_recent(pc["hooks"], [p.get("hook") for p in promos], rng)
        brand = cfg.get("brand", {})
        values = {"handle": brand.get("handle", ""), "app_name": brand.get("app_name", ""),
                  "facts_count": str(max(50, facts_count // 50 * 50))}
        _, ctx = make_promo(cfg, eligible, values, out, rng=rng, hook=hook, style=style,
                            mix=video_mix(cfg, kind, reels, rng))
        plan = ctx["audio"]
        extra = {"style": style, "hook": hook}
        caption = promo_caption(cfg, values)
        item_ids, fact_ids, cycle = [], [], state.get("cycle", 1)
    (out / "soundtrack.wav").unlink(missing_ok=True)
    extra["audio"] = plan.mix  # recorded, to compare how reels with and without music do
    if plan.song:
        extra["song"] = plan.song
    return {"format": kind, "item_ids": item_ids, "fact_ids": fact_ids, "cycle": cycle,
            "video": "reel.mp4", "cover": "cover.jpg", "caption": caption, **extra,
            **({"story": "reel.mp4"} if stories_wanted(cfg) else {})}


def wait_until_reachable(url: str, attempts: int = 6) -> None:
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=30) as resp:
                if resp.status == 200:
                    return
        except Exception:  # noqa: BLE001
            pass
        time.sleep(5 * attempt)
    raise RuntimeError(f"Image not reachable: {url}")


PLATFORMS = ("auto", "both", "instagram", "facebook")


def publish_targets(choice: str, cfg: dict) -> list[str]:
    """Where to publish. auto: Instagram, plus Facebook when [facebook] enabled and FB_PAGE_TOKEN is set."""
    if choice == "both":
        return ["instagram", "facebook"]
    if choice in ("instagram", "facebook"):
        return [choice]
    fb_on = cfg.get("facebook", {}).get("enabled", True) and os.environ.get("FB_PAGE_TOKEN", "").strip()
    return ["instagram", "facebook"] if fb_on else ["instagram"]


def make_facebook(cfg: dict):
    from .facebook import Facebook

    version = cfg.get("facebook", {}).get("api_version") or cfg.get("instagram", {}).get("api_version", "v27.0")
    return Facebook(os.environ["FB_PAGE_TOKEN"], version)


def cmd_publish(args: argparse.Namespace) -> int:
    from .facebook import FacebookError
    from .render import facebook_caption

    post = json.loads((core.OUT_DIR / "post.json").read_text(encoding="utf-8"))
    if post["slot"] == "preview":
        print("out/ contains a preview, run prepare with --slot first", file=sys.stderr)
        return 1
    cfg = core.load_config()
    targets = publish_targets(args.to, cfg)
    for name, var in (("instagram", "IG_ACCESS_TOKEN"), ("facebook", "FB_PAGE_TOKEN")):
        if name in targets and not os.environ.get(var, "").strip():
            print(f"{var} is not set (needed to publish to {name})", file=sys.stderr)
            return 1
    print(f"Publishing to: {', '.join(targets)}")

    names = [post["video"], post["cover"]] if post.get("video") else post["slides"]
    files = [core.OUT_DIR / name for name in names]
    urls: list[str] = []
    client = fb = None
    if "instagram" in targets:
        if not args.base_url:
            print("--base-url is needed to publish to Instagram", file=sys.stderr)
            return 1
        base = args.base_url.rstrip("/")
        urls = [f"{base}/{name}" for name in names]
        for url in urls:
            wait_until_reachable(url)
            print(f"OK {url}")
        client = make_client(os.environ["IG_ACCESS_TOKEN"], cfg)
    if "facebook" in targets:
        fb = make_facebook(cfg)
    fb_caption = facebook_caption(post["caption"], cfg)

    if args.dry_run:
        if client:
            account = client.account()  # fails here if the token is wrong or reaches no account
            print(f"Instagram token OK: publishes to @{account['username']} (id {account['id']})")
            if post.get("video"):
                client.publish_reel(urls[0], post["caption"], urls[1], publish=False)
                print("Video downloaded and processed by Instagram.")
        if fb:
            page = fb.page()
            print(f"Facebook token OK: publishes to the Page {page['name']!r} (id {page['id']})")
            print("Facebook caption:\n" + fb_caption)
        print("Dry run: nothing published, state unchanged.")
        return 0

    state = core.load_state()
    record = {
        "slot": post["slot"],
        "format": post["format"],
        "item_ids": post["item_ids"],
        "fact_ids": post["fact_ids"],
        "cycle": post["cycle"],
        "published_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **{k: post[k] for k in ("style", "hook", "audio", "song") if k in post},
    }
    what = f"{post['format']} {', '.join(post['item_ids'])}"

    if client:
        if post.get("video"):
            result = client.publish_reel(urls[0], post["caption"], urls[1])
        else:
            result = client.publish_images(urls, post["caption"])
        print(f"Published to Instagram {what}: {result.get('permalink') or result['id']}")
        record.update(media_id=result["id"], permalink=result.get("permalink"))

    # The post counts as published from here: save the state before trying Facebook, so that a Facebook
    # failure never makes the next run publish the same slot to Instagram again.
    if post["format"] not in core.VIDEO_KINDS:  # reels keep their own rounds of facts
        state["cycle"] = post["cycle"]
    state.setdefault("posts", []).append(record)
    if client:
        core.save_state(state)

    failed = False
    story = post.get("story")
    if client and story and stories_wanted(cfg, "instagram"):
        try:
            url = f"{args.base_url.rstrip('/')}/{story}"
            kind = {"video_url": url} if story.endswith(".mp4") else {"image_url": url}
            result = client.publish_story(**kind)
            print(f"Instagram story published: {result['id']}")
            record["instagram_story_id"] = result["id"]
        except InstagramError as exc:
            print(f"Instagram story FAILED: {exc}", file=sys.stderr)
            record["instagram_story_error"] = str(exc)[:300]
            failed = True
        core.save_state(state)

    if fb:
        try:
            if post.get("video"):
                result = fb.publish_reel(files[0], fb_caption, cover=files[1])
            else:
                result = fb.publish_photos(files, fb_caption)
            print(f"Published to Facebook {what}: {result.get('permalink') or result['id']}")
            record.update(facebook_id=result["id"], facebook_permalink=result.get("permalink"))
        except (FacebookError, OSError) as exc:
            print(f"Facebook publishing FAILED: {exc}", file=sys.stderr)
            if not client:
                return 1  # nothing was published: the slot stays due
            record["facebook_error"] = str(exc)[:300]
            failed = True
        else:
            if story and stories_wanted(cfg, "facebook"):
                core.save_state(state)  # the Facebook post is out: record it before the story
                try:
                    result = fb.publish_story(core.OUT_DIR / story)
                    print(f"Facebook story published: {result['id']}")
                    record["facebook_story_id"] = result["id"]
                except (FacebookError, OSError) as exc:
                    print(f"Facebook story FAILED: {exc}", file=sys.stderr)
                    record["facebook_story_error"] = str(exc)[:300]
                    failed = True
    core.save_state(state)
    return 1 if failed else 0


def audio_file(name, folder_key: str = "songs_dir"):
    """--song / --sound: a file name in [reel] songs_dir / sounds_dir (with or without extension,
    e.g. "Forest Watchers_2", "lion_1") or a path."""
    if not name:
        return None
    from pathlib import Path

    from .audio import settings, tracks

    path = Path(name)
    if path.exists():
        return path
    files = tracks(core.ROOT / settings(core.load_config())[folder_key])
    found = [p for p in files if name.lower() in (p.name.lower(), p.stem.lower())]
    if not found:
        raise SystemExit(f"Not found: {name} (available: {', '.join(p.name for p in files)})")
    return found[0]


def cmd_reel(args: argparse.Namespace) -> int:
    import random
    from pathlib import Path

    from .reel import make_reel, reel_post
    from .render import build_caption, build_values

    cfg, state, items = core.load_config(), core.load_state(), core.load_items()
    eligible = core.eligible_items(items, cfg)
    fresh = core.Freshness(eligible, state, cfg)
    rng = random.Random(args.seed)
    chosen = None
    if args.items:
        by_id = {i["id"]: i for i in eligible}
        ids = [x.strip().lower() for x in args.items.split(",") if x.strip()]
        missing = [x for x in ids if x not in by_id]
        if missing:
            print(f"Item not found or not eligible: {', '.join(missing)}", file=sys.stderr)
            return 1
        chosen = [by_id[x] for x in ids]
    post = reel_post(eligible, cfg, state, fresh, rng, chosen)
    facts_count = sum(len(i["facts"]) for i in items)
    values = build_values(post, cfg, facts_count)
    music = Path(args.music) if args.music else None
    texts = [x.strip() for x in args.facts.split(";")] if args.facts else None
    video, _ = make_reel(post, cfg, values, core.OUT_DIR / "reel", eligible, music=music, rng=rng,
                         texts=texts, mix=args.mix or ("music" if args.song else None), song=audio_file(args.song),
                         sound=audio_file(args.sound, "sounds_dir"), images=args.images)
    save_captions(build_caption(post, cfg, values), cfg, core.OUT_DIR / "reel")
    print(f"Facts: {', '.join(e.fact['id'] for e in post.entries)} | video: {video} (+ caption.txt)")
    return 0


def cmd_question(args: argparse.Namespace) -> int:
    import random

    from .question import load_questions, make_question, next_question, question_caption, question_post

    cfg, items = core.load_config(), core.load_items()
    questions = load_questions(cfg)
    posts = core.load_state().get("posts", [])
    args.fact = args.fact or next_question(cfg, posts, core.eligible_items(items, cfg))
    if args.fact not in questions:
        print("Choose a question: " + ", ".join(questions), file=sys.stderr)
        return 1
    post = question_post(args.fact, items)
    out = core.OUT_DIR / "question"
    facts_count = sum(len(i["facts"]) for i in items)
    values = {"app_name": cfg.get("brand", {}).get("app_name", ""), "facts_count": str(max(50, facts_count // 50 * 50))}
    video, _ = make_question(post, cfg, values, out, rng=random.Random(args.seed), song=audio_file(args.song))
    (out / "soundtrack.wav").unlink(missing_ok=True)
    save_captions(question_caption(post, cfg, values), cfg, out)
    print(f"Video: {video} (+ caption.txt)")
    return 0


def cmd_promo(args: argparse.Namespace) -> int:
    import random
    from pathlib import Path

    from .promo import make_promo

    cfg, items = core.load_config(), core.load_items()
    facts_count = sum(len(i["facts"]) for i in items)
    brand = cfg.get("brand", {})
    values = {
        "handle": brand.get("handle", ""),
        "app_name": brand.get("app_name", ""),
        "facts_count": str(max(50, facts_count // 50 * 50)),
    }
    rng = random.Random(args.seed)
    music = Path(args.music) if args.music else None
    video, _ = make_promo(cfg, core.eligible_items(items, cfg), values, core.OUT_DIR / "promo",
                          music=music, rng=rng, hook=args.hook, style=args.style,
                          mix=args.mix or ("music" if args.song else None), song=audio_file(args.song),
                          sound=audio_file(args.sound, "sounds_dir"))
    save_captions(promo_caption(cfg, values), cfg, core.OUT_DIR / "promo")
    print(f"Video: {video} (+ caption.txt)")
    return 0


def promo_caption(cfg: dict, values: dict) -> str:
    from .render import build_hashtags

    template = (core.ROOT / "template" / "captions" / "promo.txt").read_text(encoding="utf-8")
    hashtags = build_hashtags(core.Post(format="promo", entries=[], cycle=1), cfg)
    return template.format(**values, hashtags=" ".join(hashtags)).strip()


def rush_caption(post, cfg: dict, values: dict) -> str:
    """template/captions/rush.txt: for parents, like the promo's (and the promo's hashtags)."""
    from .render import build_hashtags

    template = (core.ROOT / "template" / "captions" / "rush.txt").read_text(encoding="utf-8")
    no_subjects = core.Post(format="rush", entries=[], cycle=post.cycle)
    return template.format(**values, n=len(post.entries),
                           hashtags=" ".join(build_hashtags(no_subjects, cfg))).strip()


def cmd_rush(args: argparse.Namespace) -> int:
    import random

    from .render import build_values
    from .rush import make_rush, rush_post

    cfg, state, items = core.load_config(), core.load_state(), core.load_items()
    eligible = core.eligible_items(items, cfg)
    rng = random.Random(args.seed)
    chosen = None
    if args.items:
        by_id = {i["id"]: i for i in eligible}
        ids = [x.strip().lower() for x in args.items.split(",") if x.strip()]
        missing = [x for x in ids if x not in by_id]
        if missing:
            print(f"Item not found or not eligible: {', '.join(missing)}", file=sys.stderr)
            return 1
        chosen = [by_id[x] for x in ids]
    post = rush_post(eligible, cfg, core.posts_of(state, video=True)["posts"], rng, args.count, chosen)
    values = build_values(post, cfg, sum(len(i["facts"]) for i in items))
    out = core.OUT_DIR / "rush"
    out.mkdir(parents=True, exist_ok=True)
    video, _ = make_rush(post, cfg, values, out, eligible, rng=rng,
                         mix=args.mix or ("music" if args.song else None), song=audio_file(args.song),
                         sound=audio_file(args.sound, "sounds_dir"))
    save_captions(rush_caption(post, cfg, values), cfg, out)
    (out / "soundtrack.wav").unlink(missing_ok=True)
    print(f"Facts: {', '.join(e.fact['id'] for e in post.entries)} | video: {video} (+ caption.txt)")
    return 0


def cmd_refresh_token(_: argparse.Namespace) -> int:
    token = os.environ.get("IG_ACCESS_TOKEN")
    if not token:
        print("IG_ACCESS_TOKEN is not set", file=sys.stderr)
        return 1
    if token_kind(token) != "instagram":
        # Unified Login tokens (EAA...) are not refreshed with ig_refresh_token: their expiry is set in
        # the app's login configuration. Print nothing, so the workflow leaves the secret untouched.
        print(f"Not an Instagram Login token ({describe_token(token)}): nothing to refresh.", file=sys.stderr)
        return 0
    result = refresh_token(token)
    days = int(result.get("expires_in", 0)) // 86400
    print(f"Token refreshed, valid for {days} days", file=sys.stderr)
    print(result["access_token"])
    return 0


def cmd_check_token(_: argparse.Namespace) -> int:
    token = os.environ.get("IG_ACCESS_TOKEN", "")
    if not token.strip():
        print("IG_ACCESS_TOKEN is not set or empty", file=sys.stderr)
        return 1
    print(f"Token: {describe_token(token)}")
    client = make_client(token, core.load_config())
    try:
        account = client.account()
    except InstagramError as exc:
        print(f"Instagram says: {exc}", file=sys.stderr)
        return 1
    print(f"Account OK: publishes to @{account['username']} (id {account['id']})")

    try:
        limit = client.publishing_limit()
        quota = limit.get("config", {}).get("quota_total", "?")
        print(f"Publishing OK: {limit.get('quota_usage', 0)} of {quota} API posts used in the last 24 hours")
    except InstagramError as exc:
        print(f"Publishing NOT allowed, check the instagram_content_publish permission: {exc}", file=sys.stderr)
        return 1

    if client.kind == "unified":
        info = client.token_info()
        expires = info.get("expires_at")
        if expires is None:
            print("Expiry: unknown (Meta did not say), check the login configuration in the app dashboard")
        elif int(expires) == 0:
            print("Expiry: never")
        else:
            when = datetime.fromtimestamp(int(expires), timezone.utc)
            print(f"Expiry: {when:%Y-%m-%d} ({(when - datetime.now(timezone.utc)).days} days left). "
                  "Unified Login tokens are not renewed by the bot: generate a new one before then.")
        if info.get("scopes"):
            print(f"Permissions: {', '.join(info['scopes'])}")
    return 0


def cmd_check_fb_token(_: argparse.Namespace) -> int:
    from .facebook import NEEDED_SCOPES, FacebookError, describe_token as fb_describe

    token = os.environ.get("FB_PAGE_TOKEN", "")
    if not token.strip():
        print("FB_PAGE_TOKEN is not set or empty", file=sys.stderr)
        return 1
    print(f"Token: {fb_describe(token)}")
    fb = make_facebook(core.load_config())
    try:
        page = fb.page()
    except FacebookError as exc:
        print(f"Facebook says: {exc}", file=sys.stderr)
        return 1
    print(f"Page OK: publishes to {page['name']!r} (id {page['id']})")
    info = fb.token_info()
    expires = info.get("expires_at")
    if expires is None:
        print("Expiry: unknown (Meta did not say)")
    elif int(expires) == 0:
        print("Expiry: never")
    else:
        when = datetime.fromtimestamp(int(expires), timezone.utc)
        print(f"Expiry: {when:%Y-%m-%d} ({(when - datetime.now(timezone.utc)).days} days left). "
              "A Page token taken from a long-lived user token never expires: see README.")
    scopes = info.get("scopes") or []
    if scopes:
        print(f"Permissions: {', '.join(scopes)}")
        missing = [s for s in NEEDED_SCOPES if s not in scopes]
        if missing:
            print(f"MISSING permissions: {', '.join(missing)}", file=sys.stderr)
            return 1
    return 0


def cmd_merge_state(args: argparse.Namespace) -> int:
    mine = json.loads(open(args.file, encoding="utf-8").read())
    state = core.load_state()
    known = {p["slot"] for p in state.get("posts", [])}
    new = [p for p in mine.get("posts", []) if p["slot"] not in known]
    state.setdefault("posts", []).extend(new)
    state["posts"].sort(key=lambda p: p.get("published_at") or "")
    state["cycle"] = max(state.get("cycle", 1), mine.get("cycle", 1))
    core.save_state(state)
    print(f"Merged {len(new)} post(s) into state/posted.json")
    return 0


def cmd_linkedin(args: argparse.Namespace) -> int:
    from .linkedin import make_linkedin, topics

    if not args.name:
        print("Carousels (data/linkedin/):", ", ".join(topics()) or "none")
        return 0
    out = core.OUT_DIR / "linkedin" / args.name
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    names = make_linkedin(args.name, core.load_config(), out)
    print(f"{len(names)} slides + carousel.pdf in {out}")
    for key in ("caption", "comment"):
        if (out / f"{key}.txt").exists():
            print("-" * 60 + f"\n{key}:\n" + (out / f"{key}.txt").read_text(encoding="utf-8").strip())
    return 0


def cmd_archive(args: argparse.Namespace) -> int:
    from .archive import archive

    post = json.loads((core.OUT_DIR / "post.json").read_text(encoding="utf-8"))
    fb_file = core.OUT_DIR / "caption_facebook.txt"
    fb_caption = fb_file.read_text(encoding="utf-8") if fb_file.exists() else None
    return archive(post, core.load_state(), core.load_config(), core.OUT_DIR, fb_caption, dry_run=args.dry_run)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m bot", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("due")
    p.add_argument("--force", action="store_true")
    p.add_argument("--kind", help="Kind of post (default/auto: the day's in [schedule] week; carousel with --force)")
    p.set_defaults(func=cmd_due)

    p = sub.add_parser("prepare")
    p.add_argument("--slot")
    p.add_argument("--format", choices=core.KINDS,
                   help="carousel (random format, see [formats]; the default), animal, mix, habitat, reel, question, promo or rush")
    p.add_argument("--item", help="Animal format with this item, e.g. alps/fox")
    p.add_argument("--scene", help="Habitat format with this scene, e.g. Alps")
    p.add_argument("--style", help="Promo format in this style, e.g. app_phone (default: the next in turn)")
    p.set_defaults(func=cmd_prepare)

    p = sub.add_parser("publish")
    p.add_argument("--base-url", help="Public URL of the folder with the slides (needed for Instagram)")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--to", choices=PLATFORMS, default="auto",
                   help="auto (Instagram, plus Facebook if FB_PAGE_TOKEN is set), both, instagram or facebook")
    p.set_defaults(func=cmd_publish)

    p = sub.add_parser("reel")
    p.add_argument("--items", help="Item ids, comma-separated, e.g. alps/fox,artic/narwhal,savannah/lion "
                                   "(default: random, from different places)")
    p.add_argument("--seed", type=int, help="Random seed, to render the same reel again")
    p.add_argument("--music", help="Background audio file (default: the place's ambience, see [scenes.*])")
    p.add_argument("--facts", help='Short facts to show, separated by ";" (*word* = highlighted), '
                                   'e.g. "It hears with its *feet*.;..." (default: the facts\' short texts, '
                                   "else [reel] placeholders)")
    p.add_argument("--song", help='A song from [reel] songs_dir, e.g. "Forest Watchers_2" (implies --mix music)')
    p.add_argument("--sound", help='The animal sound at the end, from [reel] sounds_dir, e.g. "lion_1" (default: random)')
    p.add_argument("--mix", choices=("ambience", "music", "music_only"),
                   help="Audio: nature ambience, a song with the ambience under it, or the song only "
                        "(default: [reel] mix)")
    p.add_argument("--images", choices=("fact", "cover"),
                   help="Illustrations: each fact's own, or the animal's main one (default: [reel] images)")
    p.set_defaults(func=cmd_reel)

    p = sub.add_parser("promo")
    p.add_argument("--hook", help="Hook line, *word* = highlighted (default: random from [promo] hooks)")
    p.add_argument("--music", help="Background audio file (default: a random track from [reel] music_dir)")
    p.add_argument("--seed", type=int, help="Random seed, to render the same reel again")
    p.add_argument("--style", help="Montage style: classic, grid, wall, tour, app, app_big, app_phone, app_tablet (default: random)")
    p.add_argument("--song", help='A song from [reel] songs_dir, e.g. "Forest Watchers_2" (implies --mix music)')
    p.add_argument("--sound", help='The animal sound at the end, from [reel] sounds_dir, e.g. "lion_1" (default: random)')
    p.add_argument("--mix", choices=("ambience", "music", "music_only"),
                   help="Audio: nature ambience, a song with the ambience under it, or the song only "
                        "(default: [promo] mix)")
    p.set_defaults(func=cmd_promo)

    p = sub.add_parser("question")
    p.add_argument("fact", nargs="?", help="A fact of data/questions.json, e.g. savannah/ostrich/2 (default: the next one)")
    p.add_argument("--seed", type=int, help="Random seed, to render the same reel again")
    p.add_argument("--song", help='A song from [reel] songs_dir, e.g. "Forest Watchers_2"')
    p.set_defaults(func=cmd_question)

    p = sub.add_parser("rush")
    p.add_argument("--items", help="Item ids, comma-separated, in order (default: random animals, the places taking turns)")
    p.add_argument("--count", type=int, help="How many animals (default: [rush] count)")
    p.add_argument("--seed", type=int, help="Random seed, to render the same reel again")
    p.add_argument("--song", help='A song from [reel] songs_dir, e.g. "Forest Watchers_2" (implies --mix music)')
    p.add_argument("--sound", help='The animal sound at the end, from [reel] sounds_dir, e.g. "lion_1" (default: random)')
    p.add_argument("--mix", choices=("ambience", "music", "music_only"),
                   help="Audio: nature ambience, a song with the ambience under it, or the song only "
                        "(default: [rush] mix)")
    p.set_defaults(func=cmd_rush)

    p = sub.add_parser("refresh-token")
    p.set_defaults(func=cmd_refresh_token)

    p = sub.add_parser("check-token")
    p.set_defaults(func=cmd_check_token)

    p = sub.add_parser("check-fb-token")
    p.set_defaults(func=cmd_check_fb_token)

    p = sub.add_parser("merge-state")
    p.add_argument("file", help="A posted.json with the posts to add")
    p.set_defaults(func=cmd_merge_state)

    p = sub.add_parser("linkedin")
    p.add_argument("name", nargs="?", help="A file of data/linkedin/ without .toml, e.g. sample")
    p.set_defaults(func=cmd_linkedin)

    p = sub.add_parser("archive")
    p.add_argument("--dry-run", action="store_true", help="Write out/release.md and print it, create nothing")
    p.set_defaults(func=cmd_archive)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
