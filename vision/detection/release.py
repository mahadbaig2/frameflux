"""Resolve immutable OP.3 detector release references from ml/registry/detector_release.yaml."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import yaml

DEFAULT_RELEASE_MANIFEST = Path(__file__).resolve().parents[2] / "ml" / "registry" / "detector_release.yaml"


@lru_cache(maxsize=4)
def _load_release_index(manifest_path: str) -> tuple[str | None, dict[tuple[str, str], str]]:
    path = Path(manifest_path)
    if not path.is_file():
        return None, {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    release_id = data.get("release_id")
    if not release_id:
        return None, {}
    index: dict[tuple[str, str], str] = {}
    for section in ("champion", "opt_in_candidate", "quarantined_benchmark_only"):
        entry = data.get(section)
        if isinstance(entry, dict) and entry.get("model_id") and entry.get("version"):
            index[(str(entry["model_id"]), str(entry["version"]))] = str(release_id)
    return str(release_id), index


def resolve_detector_release_id(
    model_id: str,
    model_version: str,
    *,
    manifest_path: Path | None = None,
) -> str | None:
    """Return the immutable OP.3 release_id matching (model_id, model_version), or None."""
    target = str((manifest_path or DEFAULT_RELEASE_MANIFEST).resolve())
    _, index = _load_release_index(target)
    return index.get((model_id, model_version))
