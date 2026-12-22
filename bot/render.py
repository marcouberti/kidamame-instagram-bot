"""Caption and carousel rendering."""

from __future__ import annotations

import io
import re
import string
from pathlib import Path

from .colors import eased_stops, fade_mask, resolve_color
from .core import ROOT, Post

KEYCAPS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣"]


def format_cfg(cfg: dict, fmt: str) -> dict:
    defaults = {"template": f"template/{fmt}.html", "caption": f"template/captions/{fmt}.txt"}
    return {**defaults, **cfg.get("formats", {}).get(fmt, {})}


def _lang(cfg: dict) -> str:
    return cfg.get("content", {}).get("language", "en")


def scene_name(cfg: dict, scene: str) -> str:
    return cfg.get("scenes", {}).get(scene, {}).get("name", scene)


def title_of(item: dict, cfg: dict) -> str:
    return item["title"][_lang(cfg)].strip()


def join_names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def build_values(post: Post, cfg: dict, facts_count: int) -> dict[str, str]:
    """Plain-text values for the caption template (see template/captions/)."""
    lang = _lang(cfg)
    brand = cfg.get("brand", {})
    cover = post.cover_item
    title = title_of(cover, cfg) if cover else ""
    names = [string.capwords(title_of(i, cfg).lower()) for i in post.items]
    lines = []
    for n, e in enumerate(post.entries):
        mark = KEYCAPS[n] if n < len(KEYCAPS) else f"{n + 1}."
        text = e.fact["text"][lang].strip()
        name = string.capwords(title_of(e.item, cfg).lower())
        if post.format in ("mix", "reel"):
            text = f"{name} ({scene_name(cfg, e.item['scene'])}): {text}"
        elif post.format == "habitat":
            text = f"{name}: {text}"
        lines.append(f"{mark} {text}")
    scene = post.scene or (cover["scene"] if cover else "")
    return {
        "title": title,
        "title_case": string.capwords(title.lower()),
        "title_lower": title.lower(),
        "scene_name": scene_name(cfg, scene) if scene else "",
        "names": join_names(names),
        "names_lower": join_names([n.lower() for n in names]),
        "n_facts": str(len(post.entries)),
        "facts": "\n\n".join(lines),
        "handle": brand.get("handle", ""),
        "app_name": brand.get("app_name", ""),
        # Rounded down to a "nice" number for "400+ facts" style copy.
        "facts_count": str(max(50, facts_count // 50 * 50)),
    }


def hashtag(text: str) -> str:
    return "#" + re.sub(r"[^\w]", "", text.lower())


def build_hashtags(post: Post, cfg: dict) -> list[str]:
    """At most max_hashtags tags, by priority:
    1. [caption] hashtags (always)
    2. one per subject of the post (if subject_hashtag)
    3. the first hashtag of each scene in the post, only if they all fit
    4. [caption] extra_hashtags, in order, to fill the remaining places
    """
    cap_cfg = cfg.get("caption", {})
    limit = int(cap_cfg.get("max_hashtags", 5))
    tags: list[str] = []

    def add(group: list[str], all_or_nothing: bool = False) -> None:
        new = [t for t in dict.fromkeys(group) if len(t) > 1 and t not in tags]
        room = limit - len(tags)
        if all_or_nothing and len(new) > room:
            return
        tags.extend(new[:room])

    add([hashtag(t) for t in cap_cfg.get("hashtags", [])])
    if cap_cfg.get("subject_hashtag", True):
        add([hashtag(title_of(i, cfg)) for i in post.items])
    scenes_cfg = cfg.get("scenes", {})
    scene_tags = [(scenes_cfg.get(sc, {}).get("hashtags") or [""])[0] for sc in dict.fromkeys(i["scene"] for i in post.items)]
    add([hashtag(t) for t in scene_tags if t], all_or_nothing=True)
    add([hashtag(t) for t in cap_cfg.get("extra_hashtags", [])])
    return tags


def build_caption(post: Post, cfg: dict, values: dict[str, str]) -> str:
    tags = build_hashtags(post, cfg)
    template = (ROOT / format_cfg(cfg, post.format)["caption"]).read_text(encoding="utf-8")
    caption = template.format(**values, hashtags=" ".join(tags)).strip()
    if post.question:  # the first line is all that shows before "more": the cover's question
        question = " ".join(post.question.replace("*", "").replace("|", " ").split())
        caption = "\n".join([f"{question} 🤔 The answer is inside!"] + caption.split("\n")[1:])
    if len(caption) > 2200:
        raise RuntimeError(f"Caption too long ({len(caption)} > 2200 characters)")
    return caption


def facebook_caption(caption: str, cfg: dict) -> str:
    """The Instagram caption adapted to Facebook ([facebook] in config.toml): "Link in bio" becomes the
    link itself (links are clickable on Facebook) and only the first max_hashtags hashtags are kept."""
    fb = cfg.get("facebook", {})
    link = fb.get("link") or cfg.get("brand", {}).get("handle", "")
    if link:
        caption = re.sub(r"(?:👉 )?Link in bio!?(?: · \S+)?", f"👉 {link}", caption)
    lines = caption.split("\n")
    if lines and lines[-1].strip() and all(w.startswith("#") for w in lines[-1].split()):
        keep = lines[-1].split()[: int(fb.get("max_hashtags", 3))]
        lines[-1] = " ".join(keep)
    return "\n".join(lines).strip()


def question_lines(question: str) -> list[list[tuple[str, bool]]]:
    """"Why do | *zebras...*" as lines of (text, highlighted) pieces: | = line break, *...* = highlighted."""
    return [[(piece, n % 2 == 1) for n, piece in enumerate(line.strip().split("*")) if piece]
            for line in question.split("|")]


def build_context(post: Post, cfg: dict, values: dict[str, str]) -> dict:
    """Variables for the Jinja2 carousel templates (see the comment at the top of template/base.html)."""
    lang = _lang(cfg)
    colors = cfg.get("colors", {})

    def item_info(item: dict) -> dict:
        title = title_of(item, cfg)
        cover = ROOT / item["cover"]
        return {
            "title": title,
            "title_case": string.capwords(title.lower()),
            "scene_name": scene_name(cfg, item["scene"]),
            "cover": cover.resolve().as_uri(),
            "bg": resolve_color(cover, item["id"], colors),
        }

    items = [item_info(i) for i in post.items]
    facts = []
    for number, e in enumerate(post.entries, start=1):
        image = ROOT / e.fact["image"]
        info = item_info(e.item) if post.format != "animal" else items[0]
        facts.append(
            {
                "number": number,
                "text": e.fact["text"][lang].strip(),
                "image": image.resolve().as_uri(),
                "bg": resolve_color(image, e.fact["id"], colors),
                "title": info["title"],
                "title_case": info["title_case"],
                "scene_name": info["scene_name"],
            }
        )
    cover = item_info(post.cover_item) if post.cover_item else items[0]
    return {
        "post": {
            "format": post.format,
            "title": values["title"],
            "title_case": values["title_case"],
            "scene_name": values["scene_name"],
            "cover": cover["cover"],
            "cover_bg": cover["bg"],
            "question": question_lines(post.question) if post.question else [],
            "subjects": items,
            "facts": facts,
        },
        "handle": values["handle"],
        "app_name": values["app_name"],
        "facts_count": values["facts_count"],
    }


def render_html(template_path: Path, context: dict) -> str:
    from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

    env = Environment(
        loader=FileSystemLoader(template_path.parent),
        autoescape=select_autoescape(["html"]),
        undefined=StrictUndefined,
    )
    env.globals.update(fade=eased_stops, mask=fade_mask)
    return env.get_template(template_path.name).render(**context)


def render_carousel(post: Post, cfg: dict, values: dict[str, str], out_dir: Path) -> list[str]:
    """Render every <section class="slide"> to out_dir/slide_N.jpg. Returns file names."""
    from PIL import Image
    from playwright.sync_api import sync_playwright

    template_path = ROOT / format_cfg(cfg, post.format)["template"]
    quality = int(cfg.get("carousel", {}).get("jpeg_quality", 95))

    page_html = render_html(template_path, build_context(post, cfg, values))
    # Written next to the template so relative paths (fonts/, assets/) keep working.
    render_file = template_path.parent / ".render.html"
    render_file.write_text(page_html, encoding="utf-8")

    names: list[str] = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1080, "height": 1350}, device_scale_factor=1)
            page.goto(render_file.resolve().as_uri(), wait_until="load")
            page.evaluate("document.fonts.ready.then(() => true)")
            page.evaluate("window.fitText && window.fitText()")
            slides = page.query_selector_all("section.slide")
            if not 2 <= len(slides) <= 10:
                raise RuntimeError(f"Instagram carousels need 2 to 10 slides, found {len(slides)}")
            for i, slide in enumerate(slides, start=1):
                name = f"slide_{i}.jpg"
                # PNG first, then JPEG without chroma subsampling: keeps the dark gradients smooth.
                png = slide.screenshot(type="png")
                with Image.open(io.BytesIO(png)) as im:
                    im.convert("RGB").save(out_dir / name, "JPEG", quality=quality, subsampling=0)
                names.append(name)
            browser.close()
    finally:
        render_file.unlink(missing_ok=True)
    return names
