"""Compare normalized content fingerprints. Emits a plan and never writes to WordPress."""

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

KEY = re.compile(r"(?:post|page|blog):/[a-zA-Z0-9_/%.-]+")
HASH = re.compile(r"[a-f0-9]{64}")
FIELDS = ("title", "body", "excerpt")
TOKEN = re.compile(r"(<!--.*?-->|<[^>]*>|\[[^\]\n]*\]|https?://[^\s<>\"']+)", re.S)
DEV_HOST = "dev-20260601.andbld.co.jp"
PROD_HOST = "andbld.co.jp"


def manifest(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate entry: {key}")
            result[key] = value
        return result

    data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)
    if not isinstance(data, dict) or any(
        not KEY.fullmatch(key) or not isinstance(value, str) or not HASH.fullmatch(value)
        for key, value in data.items()
    ):
        raise ValueError("Invalid manifest")
    return data


def plan(last_sync, production, development):
    if not production:
        raise ValueError("Production manifest is empty")
    changes = {}
    for key in sorted(last_sync.keys() | production.keys() | development.keys()):
        old = last_sync.get(key)
        source = production.get(key)
        target = development.get(key)
        if source == target:
            continue
        if source is None:
            changes[key] = "production_absent_review"
        elif old is None and target is None:
            changes[key] = "add"
        elif old is not None and target == old:
            changes[key] = "update"
        else:
            changes[key] = "development_difference_review"
    return changes


def eligible_inventory(path):
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    if not rows:
        raise ValueError("Empty inventory")
    keys = ["{}:/{}/".format(row["type"], row["slug"]) for row in rows]
    if any(not KEY.fullmatch(key) or not HASH.fullmatch(row["content"])
           for key, row in zip(keys, rows)):
        raise ValueError("Invalid inventory key or content hash")
    counts = Counter(keys)
    return {key: row for key, row in zip(keys, rows)
            if counts[key] == 1 and row["status"] == "publish" and row["parent"] == 0
            and key not in {"post:/website-renewal/", "post:/hello-world/"}}


def fingerprints(inventory):
    return {key: row["content"] for key, row in inventory.items()}


def published_inventory(path):
    return fingerprints(eligible_inventory(path))


def seed_inventory(baseline_path, production_path, development_path):
    production = published_inventory(production_path)
    development = published_inventory(development_path)
    common = production.keys() & development.keys()
    baseline = {key: production[key] for key in common if production[key] == development[key]}
    if not baseline:
        raise ValueError("No matching published content to seed")
    # Preserve the first verified snapshot if the operator repeats the command.
    with TemporaryDirectory(dir=str(baseline_path.parent)) as tmp:
        candidate = Path(tmp) / "baseline.json"
        candidate.write_text(json.dumps(baseline, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        candidate.chmod(0o600)
        try:
            os.link(str(candidate), str(baseline_path))
        except FileExistsError:
            if manifest(baseline_path) != baseline:
                raise ValueError("Baseline already exists with different values")
    print("BASELINE matched={} differing={} comparison=title_body_excerpt".format(
        len(baseline), len(common) - len(baseline)))


def review_inventory(baseline, production, development):
    """Review existing articles; additions are planned by the running sync."""
    if not baseline or not production or not development:
        raise ValueError("Baseline and both published inventories must be non-empty")
    decisions = {}
    keys = baseline.keys() | (production.keys() & development.keys())
    for key in sorted(keys):
        old = baseline.get(key)
        source = production.get(key)
        target = development.get(key)
        if source is None or target is None:
            decision = "missing_or_ineligible"
        elif source == target:
            continue
        elif old is None:
            decision = "unbased_difference"
        elif target == old:
            decision = "update_candidate"
        elif source == old:
            decision = "development_changed"
        else:
            decision = "both_changed"
        decisions[key] = decision
    return decisions


def fingerprint(values):
    title, body, excerpt = values
    material = "\x1f".join((title, body.replace(DEV_HOST, PROD_HOST), excerpt.replace(DEV_HOST, PROD_HOST)))
    return sha256(material.encode("utf-8")).hexdigest()


def preserve_development_markup(source, target):
    source_parts, target_parts = TOKEN.split(source), TOKEN.split(target)
    # An unparsed tag or shortcode is outside the text-only update path.
    if any(re.search(r"[<>\[\]]", part) for part in source_parts[::2] + target_parts[::2]):
        return None
    if [part.replace(DEV_HOST, PROD_HOST) for part in source_parts[1::2]] != [
        part.replace(DEV_HOST, PROD_HOST) for part in target_parts[1::2]
    ]:
        return None
    source_parts[1::2] = target_parts[1::2]
    return "".join(source_parts)


def prepare_updates(baseline, production, development):
    decisions = review_inventory(baseline, fingerprints(production), fingerprints(development))
    updates = []
    for key, decision in decisions.items():
        if decision != "update_candidate":
            continue
        src, dst = production[key], development[key]
        before = [dst[field] for field in FIELDS]
        source = [src[field] for field in FIELDS]
        if fingerprint(before) != dst["content"] or fingerprint(source) != src["content"]:
            raise ValueError("Raw content does not match inventory fingerprint")
        after = [source[0]] + [preserve_development_markup(new, current)
                               for new, current in zip(source[1:], before[1:])]
        if (None in after or src["thumbpath"] != dst["thumbpath"] or
                bool(src["thumb"]) != bool(dst["thumb"]) or
                (src["thumb"] and not src["thumbpath"]) or fingerprint(after) != src["content"]):
            decisions[key] = "markup_or_media_review"
            continue
        updates.append(dict(key=key, id=dst["id"], type=dst["type"], slug=dst["slug"],
                            thumb=dst["thumb"], before=before, after=after, content=src["content"]))
    return updates, decisions


def advance_baseline(path, updates, inventory):
    baseline = manifest(path)
    for update in updates:
        key = update["key"]
        if (key not in inventory or inventory[key]["id"] != update["id"] or
                inventory[key]["content"] != update["content"] or
                baseline.get(key) != fingerprint(update["before"])):
            raise ValueError("Updated article or baseline did not pass verification")
        baseline[key] = update["content"]
    with TemporaryDirectory(dir=str(path.parent)) as tmp:
        candidate = Path(tmp) / "baseline.json"
        candidate.write_text(json.dumps(baseline, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        candidate.chmod(0o600)
        os.replace(str(candidate), str(path))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--seed-inventory", action="store_true",
                      help="Record matching published fingerprints from paired runner inventories")
    mode.add_argument("--review-inventory", action="store_true",
                      help="Review existing articles using paired runner inventories and the baseline")
    mode.add_argument("--prepare-updates", type=Path, metavar="PAYLOAD")
    mode.add_argument("--advance-baseline", type=Path, metavar="PAYLOAD")
    for name in ("last_sync", "production", "development"):
        parser.add_argument(name, type=Path)
    paths = parser.parse_args()
    if paths.seed_inventory:
        seed_inventory(paths.last_sync, paths.production, paths.development)
    elif paths.prepare_updates:
        updates, decisions = prepare_updates(manifest(paths.last_sync), eligible_inventory(paths.production),
                                             eligible_inventory(paths.development))
        paths.prepare_updates.write_text(json.dumps(updates), encoding="utf-8")
        print("UPDATE_PLAN candidates={} held={}".format(len(updates), len(decisions) - len(updates)))
    elif paths.advance_baseline:
        updates = json.loads(paths.advance_baseline.read_text(encoding="utf-8"))
        advance_baseline(paths.last_sync, updates, eligible_inventory(paths.development))
        print("UPDATE_SUMMARY updated={}".format(len(updates)))
    elif paths.review_inventory:
        decisions = review_inventory(manifest(paths.last_sync), published_inventory(paths.production),
                                     published_inventory(paths.development))
        print(json.dumps({"counts": dict(Counter(decisions.values())), "decisions": decisions},
                         indent=2, ensure_ascii=False))
    else:
        print(json.dumps(plan(manifest(paths.last_sync), manifest(paths.production),
                              manifest(paths.development)), indent=2, ensure_ascii=False))
