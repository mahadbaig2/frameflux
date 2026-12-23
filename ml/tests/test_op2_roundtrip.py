"""Tests for OP.2 deterministic DVC-layout push/pull/restore and COCO/CVAT roundtrip."""
from __future__ import annotations

import json
from pathlib import Path

from ml.datasets.preprocessing import extract_samples_from_fixture
from ml.datasets.validation import build_deterministic_corpus_manifest, run_op2_roundtrip


def test_op2_deterministic_manifest_and_roundtrip(tmp_path: Path) -> None:
    manifest_path = Path("tests/fixtures/warehouse/manifest.json")
    entries1, sha1 = build_deterministic_corpus_manifest(manifest_path)
    _entries2, sha2 = build_deterministic_corpus_manifest(manifest_path)
    assert sha1 == sha2
    assert len(entries1) >= 2

    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    samples = []
    for f in raw["fixtures"]:
        if Path(f["local_path"]).is_file():
            samples.extend(extract_samples_from_fixture(f, num_samples=5))

    report = run_op2_roundtrip(manifest_path, samples, tmp_path / "op2_work")
    assert report.passed is True
    assert report.pushed_objects == report.restored_objects == report.corpus_count
    assert report.checksum_mismatches == 0
    assert report.annotation_samples_exported == report.annotation_samples_reimported == len(samples)
    assert report.revision_preserved is True
