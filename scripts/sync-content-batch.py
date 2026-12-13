"""Prepare and verify an add-only WordPress sync, with no network access."""
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET

WP = "{http://wordpress.org/export/1.2/}"
DC = "{http://purl.org/dc/elements/1.1/}"
ALIAS = ("post", "website-renewal")
TYPES = {"page", "post", "blog"}
SLUG = re.compile(r"[a-zA-Z0-9_%-]+")


def read_manifest(path):
    data = [json.loads(line) for line in Path(path).read_text().splitlines()]
    if not data:
        raise ValueError("Empty manifest")
    for row in data:
        if (row["type"] not in TYPES or not SLUG.fullmatch(row["slug"]) or
            any(type(row[k]) is not int or row[k] < 0 for k in ("id", "parent", "thumb")) or
            not all(re.fullmatch(r"[a-f0-9]{64}", row[k]) for k in ("signature", "content"))):
            raise ValueError("Invalid manifest value")
    if len({row["id"] for row in data}) != len(data):
        raise ValueError("Duplicate ID")
    return data


def key(row):
    return row["type"], row["slug"]


def plan(source, target):
    collisions, updates, selected = [], [], []
    src_counts = {}
    target_keys = {}
    target_signatures = set()
    for row in source:
        src_counts[key(row)] = src_counts.get(key(row), 0) + 1
    for row in target:
        target_keys.setdefault(key(row), []).append(row)
        target_signatures.add((row["type"], row["signature"]))
    for row in source:
        if row["status"] != "publish":
            continue
        k = key(row)
        matches = target_keys.get(k, [])
        if k == ALIAS or src_counts[k] != 1 or len(matches) > 1:
            collisions.append(k)
        elif matches:
            counterpart = matches[0]
            if counterpart["status"] != "publish":
                collisions.append(k)
            elif row["content"] != counterpart["content"]:
                updates.append(k)
        elif row["parent"] or (row["type"], row["signature"]) in target_signatures:
            collisions.append(k)
        else:
            selected.append(row)
    return dict(selected=selected, held=collisions, different=updates)


def sanitize(source_path, out_path, selected):
    # Retain the conventional wp/content/dc prefixes used by WXR parsers.
    for _, (prefix, uri) in ET.iterparse(source_path, events=("start-ns",)):
        if prefix and not re.fullmatch(r"ns[0-9]+", prefix):
            ET.register_namespace(prefix, uri)
    tree = ET.parse(source_path)
    channel = tree.getroot().find("channel")
    if channel is None:
        raise ValueError("Missing WXR channel")
    rows = {r["id"]: r for r in selected}
    attachments = {}
    seen = set()
    for item in list(channel):
        if item.tag == WP + "author":
            channel.remove(item)
            continue
        if item.tag != "item":
            continue
        ident = int(item.findtext(WP + "post_id", "0"))
        kind = item.findtext(WP + "post_type")
        slug = item.findtext(WP + "post_name")
        if not ident or ident in seen:
            raise ValueError("Duplicate or invalid WXR ID")
        seen.add(ident)
        if kind == "attachment":
            url = urlsplit(item.findtext(WP + "attachment_url", ""))
            path = unquote(url.path)
            if (url.scheme != "https" or url.netloc != "andbld.co.jp" or
                not path.startswith("/wp-content/uploads/") or any(
                    part in {".", ".."} for part in path.split("/")) or
                url.query or url.fragment or any(c in path for c in ("\\", "\r", "\n", "\x00"))):
                raise ValueError("Unexpected attachment URL")
            attachments[ident] = item
        elif (ident not in rows or (kind, slug) != key(rows[ident])
              or item.findtext(WP + "status") != "publish"):
            raise ValueError("Unexpected article in WXR")
        for comment in item.findall(WP + "comment"):
            item.remove(comment)
        creator = item.find(DC + "creator")
        if creator is not None:
            creator.text = "andbld-sync"
    if seen - attachments.keys() != rows.keys():
        raise ValueError("Exported article IDs differ from plan")
    for row in selected:
        if row["thumb"] and row["thumb"] not in attachments:
            raise ValueError("Missing featured image in export")
    tree.write(out_path, encoding="utf-8", xml_declaration=True)


def verify(before, after, selected, uploads=None):
    current = {row["id"]: row for row in after}
    if any(current.get(row["id"]) != row for row in before):
        raise ValueError("Existing development rows changed")
    for row in selected:
        matches = [item for item in after if key(row) == key(item)]
        if len(matches) != 1 or matches[0]["status"] != "publish":
            raise ValueError("Expected article is missing")
        if row["thumb"] and not matches[0]["thumb"]:
            raise ValueError("Featured image reference missing")
        if uploads is not None and row["thumb"]:
            rel = matches[0].get("thumbpath", "")
            root = Path(uploads).resolve()
            target = (root / rel).resolve()
            if not rel or root not in target.parents or not target.is_file():
                raise ValueError("Featured image file missing or outside uploads")


def main():
    command, *paths = sys.argv[1:]
    if command == "plan":
        result = plan(read_manifest(paths[0]), read_manifest(paths[1]))
        dest = Path(paths[2])
        dest.write_text(json.dumps(result), encoding="utf-8")
        print(f"PLAN added={len(result['selected'])} held={len(result['held'])} different={len(result['different'])}")
    else:
        selected = json.loads(Path(paths[2] if command == "verify" else paths[-1]).read_text(encoding="utf-8"))["selected"]
        if command == "ids":
            print(",".join(str(i) for i in sorted({r[k] for r in selected for k in ("id", "thumb") if r[k]})))
        elif command == "sanitize":
            sanitize(paths[0], paths[1], selected)
        elif command == "verify":
            verify(read_manifest(paths[0]), read_manifest(paths[1]), selected, paths[3])
            print(f"SUMMARY added={len(selected)} existing_unchanged=yes")
        else:
            raise ValueError("Unknown command")


if __name__ == "__main__":
    main()
