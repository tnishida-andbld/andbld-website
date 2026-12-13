"""Compare normalized content fingerprints. Emits a plan and never writes to WordPress."""

import argparse
import json
import re
from pathlib import Path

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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("last_sync", "production", "development"):
        parser.add_argument(name, type=Path)
    paths = parser.parse_args()
    print(json.dumps(plan(manifest(paths.last_sync), manifest(paths.production),
                          manifest(paths.development)), indent=2, ensure_ascii=False))
