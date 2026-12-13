"""Compare normalized content fingerprints. Emits a plan and never writes to WordPress."""

import argparse
from collections import Counter
import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory

KEY = re.compile(r"(?:post|page|blog):/[a-zA-Z0-9_/%.-]+")
HASH = re.compile(r"[a-f0-9]{64}")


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


def published_inventory(path):
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    if not rows:
        raise ValueError("Empty inventory")
    keys = ["{}:/{}/".format(row["type"], row["slug"]) for row in rows]
    if any(not KEY.fullmatch(key) or not HASH.fullmatch(row["content"])
           for key, row in zip(keys, rows)):
        raise ValueError("Invalid inventory key or content hash")
    counts = Counter(keys)
    return {key: row["content"] for key, row in zip(keys, rows)
            if counts[key] == 1 and row["status"] == "publish" and row["parent"] == 0
            and key not in {"post:/website-renewal/", "post:/hello-world/"}}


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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed-inventory", action="store_true",
                        help="Record matching published fingerprints from paired runner inventories")
    for name in ("last_sync", "production", "development"):
        parser.add_argument(name, type=Path)
    paths = parser.parse_args()
    if paths.seed_inventory:
        seed_inventory(paths.last_sync, paths.production, paths.development)
    else:
        print(json.dumps(plan(manifest(paths.last_sync), manifest(paths.production),
                              manifest(paths.development)), indent=2, ensure_ascii=False))
