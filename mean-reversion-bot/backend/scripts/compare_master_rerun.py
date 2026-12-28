#!/usr/bin/env python3
"""Compare two independent master-rerun output directories."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _canonical_results(path: Path) -> tuple[str, str]:
    value = _json(path)
    value.get("meta", {}).pop("created_at", None)
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(payload).hexdigest(), payload.decode()


def _dump(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def _write_manifest(output: Path) -> None:
    files = {}
    for path in sorted(output.rglob("*")):
        if path.is_file() and path.name != "manifest.json":
            files[path.relative_to(output).as_posix()] = _sha(path)
    _dump(output / "manifest.json", {"files": files})


def compare(primary: Path, repeat: Path) -> dict[str, Any]:
    primary = primary.resolve()
    repeat = repeat.resolve()
    primary_hash, _ = _canonical_results(primary / "results.json")
    repeat_hash, _ = _canonical_results(repeat / "results.json")
    excluded = {"results.json", "manifest.json", "reproducibility.json"}
    primary_files = {str(path.relative_to(primary)) for path in primary.rglob("*")
                     if path.is_file() and path.name not in excluded}
    repeat_files = {str(path.relative_to(repeat)) for path in repeat.rglob("*")
                    if path.is_file() and path.name not in excluded}
    data_names = sorted(primary_files | repeat_files)
    differences = []
    compared = []
    for name in data_names:
        first = primary / name
        second = repeat / name
        if not first.exists() or not second.exists():
            differences.append({"file": name, "reason": "missing from primary or repeat"})
            continue
        first_hash, second_hash = _sha(first), _sha(second)
        compared.append(name)
        if first_hash != second_hash:
            differences.append({"file": name, "primary_sha256": first_hash, "repeat_sha256": second_hash})
    certificate = {
        "status": "verified" if primary_hash == repeat_hash and not differences else "failed",
        "primary_results_content_sha256": primary_hash,
        "repeat_results_content_sha256": repeat_hash,
        "results_content_match": primary_hash == repeat_hash,
        "compared_files": compared,
        "byte_differences": differences,
        "difference_explanation": "results.json is compared by canonical content with created_at removed; every other file except manifest.json and reproducibility.json is compared byte-for-byte, including missing/extra files",
        "repeat_output": str(repeat),
    }
    _dump(primary / "reproducibility.json", certificate)
    _write_manifest(primary)
    _write_manifest(repeat)
    return certificate


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--primary", type=Path, required=True)
    parser.add_argument("--repeat", type=Path, required=True)
    args = parser.parse_args()
    result = compare(args.primary, args.repeat)
    print(json.dumps(result, indent=2))
    if result["status"] != "verified":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
