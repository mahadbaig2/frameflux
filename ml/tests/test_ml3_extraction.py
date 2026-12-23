"""Tests for ML.3 timestamped extraction, lineage, immutable revisions, and 50-sample audit."""
from __future__ import annotations

import json
from pathlib import Path

from ml.datasets.preprocessing import (
    audit_extracted_samples,
    extract_samples_from_fixture,
)


def test_ml3_50_sample_extraction_and_audit_across_approved_fixtures() -> None:
    manifest = json.loads(Path("tests/fixtures/warehouse/manifest.json").read_text(encoding="utf-8"))
    samples = []
    # Extract >= 50 diverse samples across all available approved fixtures on disk
    for f in manifest["fixtures"]:
        if Path(f["local_path"]).is_file():
            samples.extend(extract_samples_from_fixture(f, num_samples=15))

    assert len(samples) >= 50, f"Expected >=50 samples, got {len(samples)}"
    # Verify synthetic fixtures are explicitly marked synthetic=True
    synth = [s for s in samples if s.source_id == "synthetic-timestamp-marker"]
    assert synth and all(s.synthetic is True for s in synth)
    # Verify crop transform lineage preserved for aisle-close crop
    crops = [s for s in samples if s.source_id == "taltech-aisle-close-crop"]
    assert crops and all(s.crop_transform and "crop[" in s.crop_transform for s in crops)

    audit = audit_extracted_samples(samples, sample_size=50, seed=42)
    assert audit.audited_count == 50
    assert audit.invalid_count == 0
    assert audit.split_overlaps == 0
    assert audit.max_timestamp_error_us <= 42_000
    assert audit.passed is True


def test_ml3_audit_flags_invalid_records() -> None:
    manifest = json.loads(Path("tests/fixtures/warehouse/manifest.json").read_text(encoding="utf-8"))
    marker = next(f for f in manifest["fixtures"] if f["id"] == "synthetic-timestamp-marker")
    samples = extract_samples_from_fixture(marker, num_samples=5)
    bad = type(samples[0])(
        **{
            **{k: getattr(samples[0], k) for k in samples[0].__dataclass_fields__},
            "sample_id": "bad-001",
            "width": 0,
        }
    )
    audit = audit_extracted_samples([*samples, bad], sample_size=10)
    assert audit.passed is False
    assert audit.invalid_count == 1
    assert audit.invalid_samples[0]["sample_id"] == "bad-001"
