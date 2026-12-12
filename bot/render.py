"""Caption and carousel rendering."""

from __future__ import annotations

import html
import re
import string
from pathlib import Path

from .core import ROOT


def build_values(fact: dict, cfg: dict, facts_count: int) -> dict[str, str]:
    lang = cfg.get("content", {}).get("language", "en")
    scene_cfg = cfg.get("scenes", {}).get(fact["scene"], {})
    brand = cfg.get("brand", {})
    title = fact["title"][lang].strip()
    return {
        "title": title,
        "title_case": string.capwords(title.lower()),
        "title_lower": title.lower(),
        "fact": fact["text"][lang].strip(),
        "scene_name": scene_cfg.get("name", fact["scene"]),
        "handle": brand.get("handle", ""),
        "app_name": brand.get("app_name", ""),
        # Rounded down to a "nice" number for "400+ facts" style copy.
        "facts_count": str(max(50, facts_count // 50 * 50)),
    }


def hashtag(text: str) -> str:
    return "#" + re.sub(r"[^\w]", "", text.lower())


def build_caption(fact: dict, cfg: dict, values: dict[str, str]) -> str:
    cap_cfg = cfg.get("caption", {})
    scene_cfg = cfg.get("scenes", {}).get(fact["scene"], {})
    tags: list[str] = []
    if cap_cfg.get("subject_hashtag", True):
        tags.append(hashtag(values["title"]))
    tags += [hashtag(t) for t in cap_cfg.get("hashtags", [])]
    tags += [hashtag(t) for t in scene_cfg.get("hashtags", [])]
    unique = list(dict.fromkeys(t for t in tags if len(t) > 1))[:30]

    template = (ROOT / cap_cfg.get("template", "template/caption.txt")).read_text(encoding="utf-8")
    caption = template.format(**values, hashtags=" ".join(unique)).strip()
    if len(caption) > 2200:
        raise RuntimeError(f"Caption too long ({len(caption)} > 2200 characters)")
    return caption


def fill_template(template_html: str, values: dict[str, str], image_uri: str) -> str:
    out = template_html.replace("{{image}}", html.escape(image_uri, quote=True))
    for key, value in values.items():
        out = out.replace("{{" + key + "}}", html.escape(value))
    leftover = re.findall(r"\{\{\s*(\w+)\s*\}\}", out)
    if leftover:
        raise RuntimeError(f"Unknown placeholders in carousel template: {sorted(set(leftover))}")
    return out


def render_carousel(fact: dict, cfg: dict, values: dict[str, str], out_dir: Path) -> list[str]:
    """Render every <section class="slide"> to out_dir/slide_N.jpg. Returns file names."""
    from playwright.sync_api import sync_playwright

    car_cfg = cfg.get("carousel", {})
    template_path = ROOT / car_cfg.get("template", "template/carousel.html")
    quality = int(car_cfg.get("jpeg_quality", 90))
    image_uri = (ROOT / fact["image"]).resolve().as_uri()

    page_html = fill_template(template_path.read_text(encoding="utf-8"), values, image_uri)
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
            if not 1 <= len(slides) <= 10:
                raise RuntimeError(f"Template must have 1 to 10 slides, found {len(slides)}")
            for i, slide in enumerate(slides, start=1):
                name = f"slide_{i}.jpg"
                slide.screenshot(path=str(out_dir / name), type="jpeg", quality=quality)
                names.append(name)
            browser.close()
    finally:
        render_file.unlink(missing_ok=True)
    return names
