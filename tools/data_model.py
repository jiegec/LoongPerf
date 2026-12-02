"""Load the split LoongPerf data model.

Instruction metadata is shared by all microarchitectures and lives in
``docs/data/common/<insn>.json``.  Each microarchitecture keeps only its
measurement fragment in ``docs/data/<uarch>/<insn>.json``.  Tools consume the
merged object, which has the same shape as the old single-file format.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "docs" / "data"
COMMON_DIR = DATA_DIR / "common"
COMMON_KEYS = ("instruction", "operands")
MEASUREMENT_KEYS = ("measurement", "latencies", "throughput", "notes")


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def arch_names() -> list[str]:
    return sorted(
        path.name
        for path in DATA_DIR.iterdir()
        if path.is_dir() and path.name != "common"
    )


def common_names() -> list[str]:
    return sorted(path.stem for path in COMMON_DIR.glob("*.json"))


def measurement_paths():
    for arch in arch_names():
        for path in sorted((DATA_DIR / arch).glob("*.json")):
            yield arch, path.stem, path


def load_merged(arch: str, name: str) -> dict:
    common = load_json(COMMON_DIR / f"{name}.json")
    fragment = load_json(DATA_DIR / arch / f"{name}.json")
    overlap = set(common) & set(fragment)
    if overlap:
        raise ValueError(
            f"{arch}/{name}.json duplicates shared key(s): {', '.join(sorted(overlap))}"
        )
    return {**common, **fragment}
