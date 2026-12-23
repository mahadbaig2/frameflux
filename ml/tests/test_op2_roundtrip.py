"""Tests for OP.2 deterministic DVC-layout push/pull/restore and COCO/CVAT roundtrip."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from uuid import uuid4

import av
import numpy as np
import pytest

from backend.app.database.models import Recording
from backend.app.media.archive import compute_sha256, probe_segment
from ml.datasets.preprocessing import extract_samples_from_fixture, extract_samples_from_recording
from ml.datasets.validation import build_deterministic_corpus_manifest, run_op2_roundtrip
from ml.datasets.validation.roundtrip import export_coco_cvat_roundtrip
from vision.contracts import EventType


def _approved_fixtures_provisioned(manifest: dict) -> bool:
    for f in manifest["fixtures"]:
        p = Path(f["local_path"])
        if not p.is_file():
            return False
        if f.get("sha256") and compute_sha256(p) != f["sha256"]:
            return False
    return True


def test_op2_deterministic_manifest_and_roundtrip(tmp_path: Path) -> None:
    manifest_path = Path("tests/fixtures/warehouse/manifest.json")
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not _approved_fixtures_provisioned(raw):
        pytest.skip("Separately provisioned approved A.3 fixtures with pinned manifest digests not present")
    entries1, sha1 = build_deterministic_corpus_manifest(manifest_path)
    _entries2, sha2 = build_deterministic_corpus_manifest(manifest_path)
    assert sha1 == sha2
    assert len(entries1) >= 2

    samples = []
    for f in raw["fixtures"]:
        samples.extend(extract_samples_from_fixture(f, num_samples=5))

    report = run_op2_roundtrip(manifest_path, samples, tmp_path / "op2_work")
    assert report.passed is True
    assert report.pushed_objects == report.restored_objects == report.corpus_count
    assert report.checksum_mismatches == 0
    assert report.annotation_samples_exported == report.annotation_samples_reimported == len(samples)
    assert report.revision_preserved is True
    assert report.pts_lineage_preserved is True


def test_op2_deterministic_manifest_and_roundtrip_generated_corpus(tmp_path: Path) -> None:
    clips = []
    samples = []
    for idx, split in enumerate(("dev", "val")):
        mp4_path = tmp_path / f"gen_{split}.mp4"
        with av.open(str(mp4_path), mode="w") as container:
            stream = container.add_stream("libx264", rate=10)
            stream.width = 64
            stream.height = 64
            stream.pix_fmt = "yuv420p"
            stream.time_base = Fraction(1, 90000)
            for i in range(6):
                arr = np.full((64, 64, 3), fill_value=(20 + idx * 50 + i * 10) % 255, dtype=np.uint8)
                frame = av.VideoFrame.from_ndarray(arr, format="rgb24")
                frame.pts = i * 9_000
                frame.time_base = Fraction(1, 90000)
                for pkt in stream.encode(frame):
                    container.mux(pkt)
            for pkt in stream.encode():
                container.mux(pkt)
        sha = compute_sha256(mp4_path)
        clips.append(
            {
                "id": f"gen-fixture-{split}",
                "recording_group": f"grp_gen_{split}",
                "footage_kind": "synthetic_timestamp_mechanics",
                "local_path": mp4_path.as_posix(),
                "sha256": sha,
                "split": split,
                "source_time_origin_utc": "2026-12-18T00:00:00Z",
            }
        )

    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps({"fixtures": clips}, indent=2), encoding="utf-8")
    entries1, sha1 = build_deterministic_corpus_manifest(manifest_path)
    _entries2, sha2 = build_deterministic_corpus_manifest(manifest_path)
    assert sha1 == sha2
    assert len(entries1) == 2

    for f in clips:
        samples.extend(extract_samples_from_fixture(f, num_samples=4))

    report = run_op2_roundtrip(manifest_path, samples, tmp_path / "op2_work")
    assert report.passed is True
    assert report.pushed_objects == report.restored_objects == 2
    assert report.checksum_mismatches == 0
    assert report.annotation_samples_exported == report.annotation_samples_reimported == 8
    assert report.revision_preserved is True
    assert report.pts_lineage_preserved is True


def test_op2_nonzero_origin_pts_lineage_survives_reimport(tmp_path: Path) -> None:
    mp4_path = tmp_path / "nonzero_op2.mp4"
    origin_ticks = 450_000  # 5.0s at 90kHz -> origin_pts_us = 5_000_000
    step_ticks = 9_000
    with av.open(str(mp4_path), mode="w") as container:
        stream = container.add_stream("libx264", rate=10)
        stream.width = 64
        stream.height = 64
        stream.pix_fmt = "yuv420p"
        stream.time_base = Fraction(1, 90000)
        for i in range(10):
            arr = np.full((64, 64, 3), fill_value=25 + i * 15, dtype=np.uint8)
            frame = av.VideoFrame.from_ndarray(arr, format="rgb24")
            frame.pts = origin_ticks + i * step_ticks
            frame.time_base = Fraction(1, 90000)
            for pkt in stream.encode(frame):
                container.mux(pkt)
        for pkt in stream.encode():
            container.mux(pkt)

    probe = probe_segment(mp4_path)
    assert probe.origin_pts_us > 0
    t0 = datetime(2026, 12, 18, 0, 0, 0, tzinfo=UTC)
    rec = Recording(
        id=str(uuid4()),
        source_id="src-op2-nonzero",
        epoch_id="ep-op2-nonzero",
        storage_key=mp4_path.as_posix(),
        capture_start=t0,
        capture_end=t0 + timedelta(microseconds=probe.duration_us),
        origin_pts_us=probe.origin_pts_us,
        duration_us=probe.duration_us,
        clock_quality="declared_file_origin",
        codec=probe.codec,
        width=probe.width,
        height=probe.height,
        fps=probe.fps,
        byte_size=probe.byte_size,
        sha256=compute_sha256(mp4_path),
        status="ready",
    )
    ml6_labels = [
        EventType.OBJECT_APPEARED.value,
        EventType.OBJECT_ENTERED_ZONE.value,
        EventType.OBJECT_CROSSED_LINE.value,
        EventType.OBJECT_EXITED_ZONE.value,
    ]
    samples = extract_samples_from_recording(
        rec,
        mp4_path,
        num_samples=5,
        trajectory_labels=ml6_labels,
    )
    exp_dir = tmp_path / "ann_nonzero"
    exp_n, reimp_n, ok = export_coco_cvat_roundtrip(samples, exp_dir)
    assert exp_n == reimp_n == 5
    assert ok is True

    payload = json.loads((exp_dir / "annotations_coco_cvat.json").read_text(encoding="utf-8"))
    assert set(ml6_labels).issubset(set(payload["info"]["ml6_event_labels"]))
    for orig, img in zip(samples, payload["images"], strict=True):
        lin = img["frameflux_lineage"]
        assert lin["recording_id"] == rec.id
        assert lin["revision_id"] == orig.revision_id
        assert lin["origin_pts_us"] == rec.origin_pts_us > 0
        assert lin["recording_offset_us"] == orig.recording_offset_us
        assert lin["source_pts_us"] == orig.source_pts_us
        assert lin["source_pts_us"] != lin["recording_offset_us"]
        assert lin["source_pts_us"] == lin["origin_pts_us"] + lin["recording_offset_us"]
        assert lin["trajectory_labels"] == ml6_labels
