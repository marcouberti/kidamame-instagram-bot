#!/usr/bin/env python3
"""Export facts and illustrations from the Kidamame Discovery Unity project.

Reads the ItemData assets (Assets/Data/Scenes/**.asset), resolves the localized
strings from the Unity Localization string tables and the fact illustrations via
the .meta GUIDs, then writes:

  data/items.json          all animals/plants/places with title, cover image and facts,
                           texts in every available language
  data/images/<scene>/...  cover and fact illustrations, converted to JPEG (max 1080px)

Usage:
  python tools/export_facts.py --unity ../kidamame-discovery-unity

Requires: pip install pillow pyyaml. Run it again whenever new facts are added.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import yaml
from PIL import Image

try:
    from yaml import CSafeLoader as YamlLoader
except ImportError:  # pragma: no cover
    from yaml import SafeLoader as YamlLoader

REPO_ROOT = Path(__file__).resolve().parent.parent
MAX_IMAGE_SIDE = 1080
JPEG_QUALITY = 88

GUID_RE = re.compile(r"^guid: ([0-9a-f]{32})", re.MULTILINE)
UNITY_DOC_RE = re.compile(r"^--- !u!\d+ &\d+.*$", re.MULTILINE)


def load_unity_yaml(path: Path) -> dict:
    """Load a single-document Unity YAML asset and return its MonoBehaviour body."""
    text = path.read_text(encoding="utf-8")
    text = "\n".join(l for l in text.splitlines() if not l.startswith("%"))
    text = UNITY_DOC_RE.sub("---", text)
    doc = yaml.load(text, Loader=YamlLoader)
    return doc.get("MonoBehaviour", doc)


def build_guid_index(assets_dir: Path) -> dict[str, Path]:
    index: dict[str, Path] = {}
    for meta in assets_dir.rglob("*.meta"):
        try:
            head = meta.read_text(encoding="utf-8", errors="ignore")[:400]
        except OSError:
            continue
        match = GUID_RE.search(head)
        if match:
            index[match.group(1)] = meta.with_suffix("")
    return index


def parse_shared_data(path: Path) -> dict[str, str]:
    """Return {entry id: key} from a '<Table> Shared Data.asset' file."""
    data = load_unity_yaml(path)
    return {str(e["m_Id"]): str(e["m_Key"]) for e in data.get("m_Entries") or []}


def parse_string_table(path: Path) -> dict[str, str]:
    """Return {entry id: localized text} from a '<Table>_<lang>.asset' file."""
    data = load_unity_yaml(path)
    return {
        str(e["m_Id"]): str(e["m_Localized"]).replace("\u00a0", " ").strip()
        for e in data.get("m_TableData") or []
        if e.get("m_Localized")
    }


def load_tables(loc_dir: Path) -> dict[str, dict[str, dict[str, str]]]:
    """Return {collection: {lang: {key: text}}}."""
    tables: dict[str, dict[str, dict[str, str]]] = {}
    for shared in loc_dir.rglob("* Shared Data.asset"):
        collection = shared.name[: -len(" Shared Data.asset")]
        id_to_key = parse_shared_data(shared)
        per_lang: dict[str, dict[str, str]] = {}
        for table in shared.parent.glob(f"{collection}_*.asset"):
            lang = table.stem[len(collection) + 1 :]
            by_id = parse_string_table(table)
            per_lang[lang] = {id_to_key[i]: t for i, t in by_id.items() if i in id_to_key}
        tables[collection] = per_lang
    return tables


def parse_item(path: Path) -> dict:
    """Minimal parser for an ItemData asset."""
    data = load_unity_yaml(path)
    title = data["title"]
    facts = []
    for fact in data.get("facts") or []:
        ref = fact["factText"]
        facts.append(
            {
                "collection": ref["m_TableReference"]["m_TableCollectionName"],
                "key": ref["m_TableEntryReference"]["m_Key"],
                "sprite_guid": (fact.get("factSprite") or {}).get("guid"),
            }
        )
    return {
        "collection": title["m_TableReference"]["m_TableCollectionName"],
        "title_key": title["m_TableEntryReference"]["m_Key"],
        "preview_guid": (data.get("previewImage") or {}).get("guid"),
        "facts": facts,
    }


def export_image(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as img:
        img = img.convert("RGBA")
        background = Image.new("RGBA", img.size, (255, 255, 255, 255))
        img = Image.alpha_composite(background, img).convert("RGB")
        img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE), Image.LANCZOS)
        img.save(dst, "JPEG", quality=JPEG_QUALITY, optimize=True, progressive=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--unity", required=True, type=Path, help="Path to the Unity project root")
    parser.add_argument("--out", type=Path, default=REPO_ROOT / "data", help="Output data folder")
    args = parser.parse_args()

    assets = args.unity / "Assets"
    scenes_dir = assets / "Data" / "Scenes"
    if not scenes_dir.is_dir():
        print(f"Unity scenes folder not found: {scenes_dir}", file=sys.stderr)
        return 1

    print("Indexing GUIDs...")
    guid_index = build_guid_index(assets)
    print("Loading string tables...")
    tables = load_tables(assets / "Localization")

    out_dir: Path = args.out
    items_out = []
    warnings = []

    def copy_image(src: Path, rel: Path) -> str:
        dst = out_dir / rel
        if not dst.exists() or dst.stat().st_mtime < src.stat().st_mtime:
            export_image(src, dst)
        return f"data/{rel.as_posix()}"

    for item_path in sorted(scenes_dir.rglob("*.asset")):
        scene = item_path.parent.name
        item_id = item_path.stem
        full_id = f"{scene.lower()}/{item_id}"
        item = parse_item(item_path)
        langs = tables.get(item["collection"], {})
        title = {lang: t[item["title_key"]] for lang, t in langs.items() if item["title_key"] in t}

        cover_src = guid_index.get(item["preview_guid"] or "")
        if not cover_src or not cover_src.exists():
            warnings.append(f"{full_id}: preview image not found, skipped")
            continue
        cover = copy_image(cover_src, Path("images") / scene.lower() / f"{item_id}_cover.jpg")
        facts_out = []

        for index, fact in enumerate(item["facts"], start=1):
            fact_id = f"{scene.lower()}/{item_id}/{index}"
            fact_langs = tables.get(fact["collection"], {})
            text = {lang: t[fact["key"]] for lang, t in fact_langs.items() if fact["key"] in t}
            src = guid_index.get(fact["sprite_guid"] or "")
            if not src or not src.exists():
                warnings.append(f"{fact_id}: illustration not found")
                continue
            if not text:
                warnings.append(f"{fact_id}: no localized text for key {fact['key']}")
                continue
            image = copy_image(src, Path("images") / scene.lower() / f"{item_id}_{index}.jpg")
            facts_out.append({"id": fact_id, "index": index, "text": text, "image": image})

        if not facts_out:
            warnings.append(f"{full_id}: no facts, skipped")
            continue
        items_out.append(
            {"id": full_id, "scene": scene, "item": item_id, "title": title, "cover": cover, "facts": facts_out}
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "items.json").write_text(
        json.dumps(items_out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    old = out_dir / "facts.json"
    if old.exists():
        old.unlink()
    n_facts = sum(len(i["facts"]) for i in items_out)
    print(f"Exported {len(items_out)} items ({n_facts} facts) to {out_dir / 'items.json'}")
    for warning in warnings:
        print(f"WARNING {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
