"""LinkedIn carousels: the app's illustrations, whole and large, each with one short line, written by hand
in data/linkedin/<name>.toml. Rendered with template/linkedin.html into out/linkedin/<name>/: slide_N.jpg,
carousel.pdf (what LinkedIn takes as a document carousel) and, if the file has them, caption.txt and
comment.txt. Posted by hand: nothing here publishes."""

from __future__ import annotations

import io
import re
from pathlib import Path

from markupsafe import Markup, escape

from .colors import resolve_color
from .core import ROOT, load_items, tomllib
from .render import render_html

TOPICS_DIR = ROOT / "data" / "linkedin"
TEMPLATE = ROOT / "template" / "linkedin.html"
TITLE_SIZE = {"image": 92, "end": 72}


def topics() -> list[str]:
    return sorted(p.stem for p in TOPICS_DIR.glob("*.toml"))


def load_topic(name: str) -> dict:
    path = TOPICS_DIR / f"{name}.toml"
    if not path.exists():
        raise SystemExit(f"No carousel {name!r} in data/linkedin/ (there are: {', '.join(topics()) or 'none'})")
    with path.open("rb") as fh:
        return tomllib.load(fh)


def rich(text: str, values: dict) -> Markup:
    """Escaped text with {values} filled in and *word* highlighted."""
    html = str(escape(text.strip().format(**values)))
    return Markup(re.sub(r"\*(.+?)\*", r"<em>\1</em>", html))


def rgb(color: str) -> str:
    """"#1c2f45" -> "28, 47, 69"."""
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise SystemExit(f"bg must be a color like \"#1c2f45\", not {color!r}")
    return ", ".join(str(int(color[i:i + 2], 16)) for i in (1, 3, 5))


def find_image(ref: str, items: list[dict]) -> Path:
    """"alps/fox" -> the animal's title illustration; "alps/fox/2" -> the one of that fact."""
    for item in items:
        if item["id"] == ref:
            return ROOT / item["cover"]
        for fact in item["facts"]:
            if fact["id"] == ref:
                return ROOT / fact["image"]
    raise SystemExit(f"Unknown image {ref!r}: use an item id (alps/fox) or a fact id (alps/fox/2), see data/items.json")


def build_context(topic: dict, cfg: dict) -> tuple[dict, dict]:
    raw = topic.get("slides") or []
    if not raw:
        raise SystemExit("The carousel has no [[slides]]")
    stray = [k for k in ("caption", "comment") if k in raw[-1]]
    if stray:
        raise SystemExit(f"Put {' and '.join(stray)} before the first [[slides]]: below it TOML puts them in the last slide")

    brand = cfg.get("brand", {})
    items = load_items()
    values = {
        "app_name": brand.get("app_name", ""),
        "handle": brand.get("handle", ""),
        "facts_count": str(max(50, sum(len(i["facts"]) for i in items) // 50 * 50)),
        "link": cfg.get("facebook", {}).get("link") or brand.get("handle", ""),
    }
    slides = []
    for page, s in enumerate(raw, start=1):
        kind = s.get("type", "image")
        if kind not in TITLE_SIZE:
            raise SystemExit(f"Slide {page}: type must be image or end, not {kind!r}")
        if not s.get("image"):
            raise SystemExit(f"Slide {page} has no image")
        image = find_image(s["image"], items)
        slides.append({
            "type": kind,
            "image": image.resolve().as_uri(),
            "bg": rgb(s["bg"]) if s.get("bg") else resolve_color(image, s["image"], cfg.get("colors", {})),
            "title": rich(s.get("title", ""), values),
            "text": rich(s.get("text", ""), values),
            "size": int(s.get("size", TITLE_SIZE[kind])),
            "page": page,
            "pages": len(raw),
        })
    return {"slides": slides, "handle": values["handle"], "app_name": values["app_name"]}, values


def jpeg_pdf(images: list[Path], pdf: Path) -> None:
    """A PDF with one page per JPEG, the JPEG data embedded as it is (no re-encoding): the pages are exactly
    the slide images. (Chromium's own PDF is much heavier and draws masks and shadows as boxes.)"""
    from PIL import Image

    objects: list[bytes] = []
    kids = []
    for image in images:
        with Image.open(image) as im:
            w, h = im.size
        data = image.read_bytes()
        n = len(objects) + 3  # 1 = catalog, 2 = pages
        objects.append(b"<< /Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB "
                       b"/BitsPerComponent 8 /Filter /DCTDecode /Length %d >>\nstream\n" % (w, h, len(data))
                       + data + b"\nendstream")
        draw = b"q %d 0 0 %d 0 0 cm /Im Do Q" % (w, h)
        objects.append(b"<< /Length %d >>\nstream\n" % len(draw) + draw + b"\nendstream")
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Resources << /XObject << /Im %d 0 R >> >> "
                       b"/Contents %d 0 R >>" % (w, h, n, n + 1))
        kids.append(n + 2)
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % k for k in kids), len(kids))] + objects
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    pdf.write_bytes(bytes(out))


def make_linkedin(name: str, cfg: dict, out_dir: Path) -> list[str]:
    """Render the carousel into out_dir. Returns the slide file names."""
    from PIL import Image
    from playwright.sync_api import sync_playwright

    topic = load_topic(name)
    context, values = build_context(topic, cfg)
    quality = int(cfg.get("carousel", {}).get("jpeg_quality", 95))

    # Written next to the template so relative paths (fonts/, assets/) keep working.
    render_file = TEMPLATE.parent / ".render-linkedin.html"
    render_file.write_text(render_html(TEMPLATE, context), encoding="utf-8")
    names: list[str] = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 1080, "height": 1350}, device_scale_factor=1)
            page.goto(render_file.resolve().as_uri(), wait_until="load")
            page.evaluate("document.fonts.ready.then(() => true)")
            for i, slide in enumerate(page.query_selector_all("section.slide"), start=1):
                with Image.open(io.BytesIO(slide.screenshot(type="png"))) as im:
                    im.convert("RGB").save(out_dir / f"slide_{i}.jpg", "JPEG", quality=quality, subsampling=0)
                names.append(f"slide_{i}.jpg")
            browser.close()
    finally:
        render_file.unlink(missing_ok=True)

    jpeg_pdf([out_dir / n for n in names], out_dir / "carousel.pdf")
    for key in ("caption", "comment"):
        if topic.get(key):
            (out_dir / f"{key}.txt").write_text(topic[key].strip().format(**values) + "\n", encoding="utf-8")
    return names
