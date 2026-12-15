"""Archive of the latest posts as GitHub releases, to reuse them by hand on other platforms
(TikTok, LinkedIn...): one release per published post, with its video or slides attached and the
captions ready to copy in the notes. Only the newest [archive] keep are kept.

Releases, not files in the repo: their attachments stay out of the git history, so deleting an old
release really frees its space. Needs the GitHub CLI (gh) and GH_TOKEN, as on GitHub Actions."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Optional

PREFIX = "post-"
DEFAULTS = {"enabled": True, "keep": 20}


def settings(cfg: dict) -> dict:
    return {**DEFAULTS, **cfg.get("archive", {})}


def tag_for(slot: str) -> str:
    """Git tags take no ':' (2026-12-15T19:00 -> post-2026-12-15T19-00)."""
    return PREFIX + slot.replace(":", "-")


def published_record(state: dict, slot: str) -> Optional[dict]:
    """The state record of the slot, if it went out somewhere (Instagram or Facebook)."""
    for record in reversed(state.get("posts", [])):
        if record.get("slot") == slot and (record.get("media_id") or record.get("facebook_id")):
            return record
    return None


def _label(item_id: str) -> str:
    return item_id.rsplit("/", 1)[-1].replace("_", " ").title()


def title_for(post: dict, record: dict, cfg: dict) -> str:
    date = (record.get("published_at") or "")[:10]
    kind = post["format"]
    items = post["item_ids"]
    if kind == "habitat" and items:
        folder = items[0].split("/", 1)[0]
        scenes = {key.lower(): scene.get("name", key) for key, scene in cfg.get("scenes", {}).items()}
        what = scenes.get(folder, folder.title())
    elif len(items) == 1:
        what = _label(items[0])
    elif items:
        what = f"{len(items)} animals"
    else:
        what = ""
    return " · ".join(part for part in (date, kind.capitalize(), what) if part)


def notes_for(post: dict, record: dict, fb_caption: Optional[str]) -> str:
    links = [f"[Instagram]({record['permalink']})" if record.get("permalink") else "",
             f"[Facebook]({record['facebook_permalink']})" if record.get("facebook_permalink") else ""]
    links = " · ".join(link for link in links if link)
    parts = [f"**{post['format']}** · slot `{post['slot']}`" + (f" · {links}" if links else "")]
    if post.get("song"):
        parts.append(f"Music: {post['song']}")
    parts += ["### Caption with “Link in bio” (TikTok, Instagram)", "```text\n" + post["caption"].strip() + "\n```"]
    if fb_caption:
        parts += ["### Caption with the website link (LinkedIn, Facebook)", "```text\n" + fb_caption.strip() + "\n```"]
    return "\n\n".join(parts) + "\n"


def media_files(post: dict, out_dir: Path) -> list[Path]:
    names = [post["video"], post["cover"]] if post.get("video") else post["slides"]
    return [out_dir / name for name in names if (out_dir / name).exists()]


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def old_tags(keep: int) -> list[str]:
    """Tags of our releases beyond the newest `keep`, newest by creation date."""
    data = json.loads(gh("release", "list", "--limit", "1000", "--json", "tagName,createdAt"))
    ours = sorted((r for r in data if r["tagName"].startswith(PREFIX)), key=lambda r: r["createdAt"], reverse=True)
    return [r["tagName"] for r in ours[keep:]]


def archive(post: dict, state: dict, cfg: dict, out_dir: Path, fb_caption: Optional[str],
            dry_run: bool = False) -> int:
    opts = settings(cfg)
    if not opts["enabled"]:
        print("Archive disabled ([archive] enabled = false).")
        return 0
    record = published_record(state, post["slot"])
    if not record:
        print(f"Slot {post['slot']} was not published: nothing to archive.")
        return 0

    tag, title = tag_for(post["slot"]), title_for(post, record, cfg)
    notes = notes_for(post, record, fb_caption)
    files = media_files(post, out_dir)
    notes_file = out_dir / "release.md"
    notes_file.write_text(notes, encoding="utf-8")
    print(f"Release {tag}: {title} ({', '.join(f.name for f in files)})")
    if dry_run:
        print(notes)
        return 0

    try:
        gh("release", "view", tag)
        print(f"{tag} already exists: left as it is.")
    except subprocess.CalledProcessError:
        gh("release", "create", tag, *map(str, files), "--title", title, "--notes-file", str(notes_file),
           "--latest=false")
        print(f"Created release {tag}")

    for old in old_tags(int(opts["keep"])):
        gh("release", "delete", old, "--cleanup-tag", "--yes")
        print(f"Deleted old release {old}")
    return 0
