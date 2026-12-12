"""Command line entry point: python -m bot <command>.

Commands:
  due [--force]                Is a post due now? Writes due/slot to $GITHUB_OUTPUT.
  prepare [--slot S] [--fact ID]
                               Pick a fact, render slides + caption into out/.
                               Without --slot it is a local preview (state untouched).
  publish --base-url URL [--dry-run]
                               Publish out/ to Instagram and record it in state/posted.json.
  refresh-token                Print a refreshed long-lived token (reads IG_ACCESS_TOKEN).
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

from . import core
from .instagram import Instagram, refresh_token
from .render import build_caption, build_values, render_carousel


def set_output(**values: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            for key, value in values.items():
                fh.write(f"{key}={value}\n")


def cmd_due(args: argparse.Namespace) -> int:
    cfg, state = core.load_config(), core.load_state()
    slot = f"manual-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}" if args.force else core.due_slot(cfg, state)
    print(f"Due slot: {slot}" if slot else "Nothing to publish now.")
    set_output(due="true" if slot else "false", slot=slot or "")
    return 0


def cmd_prepare(args: argparse.Namespace) -> int:
    cfg, state, facts = core.load_config(), core.load_state(), core.load_facts()
    if args.fact:
        fact = next((f for f in facts if f["id"] == args.fact), None)
        if not fact:
            print(f"Fact not found: {args.fact}", file=sys.stderr)
            return 1
        pick = core.Pick(fact=fact, cycle=int(state.get("cycle", 1)))
    else:
        pick = core.pick_fact(facts, cfg, state)

    out = core.OUT_DIR
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)

    values = build_values(pick.fact, cfg, len(facts))
    caption = build_caption(pick.fact, cfg, values)
    slides = render_carousel(pick.fact, cfg, values, out)

    post = {
        "slot": args.slot or "preview",
        "fact_id": pick.fact["id"],
        "cycle": pick.cycle,
        "slides": slides,
        "caption": caption,
    }
    (out / "post.json").write_text(json.dumps(post, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "caption.txt").write_text(caption + "\n", encoding="utf-8")
    print(f"Fact: {pick.fact['id']} | slides: {', '.join(slides)} | output: {out}")
    print("-" * 60)
    print(caption)
    print("-" * 60)
    return 0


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


def cmd_publish(args: argparse.Namespace) -> int:
    post = json.loads((core.OUT_DIR / "post.json").read_text(encoding="utf-8"))
    if post["slot"] == "preview":
        print("out/ contains a preview, run prepare with --slot first", file=sys.stderr)
        return 1
    urls = [f"{args.base_url.rstrip('/')}/{name}" for name in post["slides"]]
    for url in urls:
        wait_until_reachable(url)
        print(f"OK {url}")

    if args.dry_run:
        print("Dry run: nothing published, state unchanged.")
        return 0

    token = os.environ.get("IG_ACCESS_TOKEN")
    if not token:
        print("IG_ACCESS_TOKEN is not set", file=sys.stderr)
        return 1
    cfg = core.load_config()
    client = Instagram(token, cfg.get("instagram", {}).get("api_version", "v23.0"))
    result = client.publish_images(urls, post["caption"])
    print(f"Published {post['fact_id']}: {result.get('permalink') or result['id']}")

    state = core.load_state()
    state["cycle"] = post["cycle"]
    state.setdefault("posts", []).append(
        {
            "slot": post["slot"],
            "fact_id": post["fact_id"],
            "cycle": post["cycle"],
            "published_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "media_id": result["id"],
            "permalink": result.get("permalink"),
        }
    )
    core.save_state(state)
    return 0


def cmd_refresh_token(_: argparse.Namespace) -> int:
    token = os.environ.get("IG_ACCESS_TOKEN")
    if not token:
        print("IG_ACCESS_TOKEN is not set", file=sys.stderr)
        return 1
    result = refresh_token(token)
    days = int(result.get("expires_in", 0)) // 86400
    print(f"Token refreshed, valid for {days} days", file=sys.stderr)
    print(result["access_token"])
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m bot", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("due")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_due)

    p = sub.add_parser("prepare")
    p.add_argument("--slot")
    p.add_argument("--fact", help="Fact id, e.g. alps/fox/1 (default: random)")
    p.set_defaults(func=cmd_prepare)

    p = sub.add_parser("publish")
    p.add_argument("--base-url", required=True, help="Public URL of the folder with the slides")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_publish)

    p = sub.add_parser("refresh-token")
    p.set_defaults(func=cmd_refresh_token)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
