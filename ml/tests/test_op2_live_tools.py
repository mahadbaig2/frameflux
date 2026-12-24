"""Tests for OP.2 live FiftyOne/CVAT readiness probe and roundtrip harness."""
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
from ml.datasets.preprocessing import extract_samples_from_recording
from ml.datasets.validation import (
    LiveToolUnavailableError,
    export_coco_cvat_roundtrip,
    probe_live_tool_readiness,
    run_live_cvat_roundtrip,
    run_live_fiftyone_roundtrip,
    verify_lineage_roundtrip_contract,
)
from scripts.warehouse.verify_op2_live_tools import main as verify_cli_main
from vision.contracts import EventType


def _make_nonzero_samples(tmp_path: Path):
    mp4_path = tmp_path / "nonzero_live_tools.mp4"
    origin_ticks = 270_000  # 3.0s at 90kHz -> origin_pts_us = 3_000_000
    step_ticks = 9_000
    with av.open(str(mp4_path), mode="w") as container:
        stream = container.add_stream("libx264", rate=10)
        stream.width = 64
        stream.height = 64
        stream.pix_fmt = "yuv420p"
        stream.time_base = Fraction(1, 90000)
        for i in range(6):
            arr = np.full((64, 64, 3), fill_value=30 + i * 20, dtype=np.uint8)
            frame = av.VideoFrame.from_ndarray(arr, format="rgb24")
            frame.pts = origin_ticks + i * step_ticks
            frame.time_base = Fraction(1, 90000)
            for pkt in stream.encode(frame):
                container.mux(pkt)
        for pkt in stream.encode():
            container.mux(pkt)

    probe = probe_segment(mp4_path)
    t0 = datetime(2026, 12, 18, 0, 0, 0, tzinfo=UTC)
    rec = Recording(
        id=str(uuid4()),
        source_id="src-op2-live",
        epoch_id="ep-op2-live",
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
    samples = extract_samples_from_recording(
        rec,
        mp4_path,
        num_samples=4,
        trajectory_labels=[EventType.OBJECT_ENTERED_ZONE.value],
    )
    return samples


def test_probe_live_tool_readiness_distinguishes_local_only() -> None:
    report = probe_live_tool_readiness(env={})
    assert report.local_json_roundtrip_only is True
    assert report.live_fiftyone_ready is False
    assert report.live_cvat_ready is False
    assert "env:FIFTYONE_DATABASE_URI|FIFTYONE_SERVER_URI" in report.missing_items
    assert "env:CVAT_HOST" in report.missing_items


def test_live_roundtrip_raises_when_tools_unavailable(tmp_path: Path) -> None:
    samples = _make_nonzero_samples(tmp_path)
    exp_dir = tmp_path / "export"
    export_coco_cvat_roundtrip(samples, exp_dir)
    coco_json = exp_dir / "annotations_coco_cvat.json"

    readiness = probe_live_tool_readiness(env={})
    if not readiness.fiftyone_pkg_available:
        with pytest.raises(LiveToolUnavailableError):
            run_live_fiftyone_roundtrip(coco_json, samples, tmp_path / "fo")
    if not readiness.cvat_sdk_pkg_available:
        with pytest.raises(LiveToolUnavailableError):
            run_live_cvat_roundtrip(coco_json, samples, tmp_path / "cvat")


def test_live_fiftyone_and_cvat_adapters_preserve_lineage(tmp_path: Path) -> None:
    samples = _make_nonzero_samples(tmp_path)
    exp_dir = tmp_path / "export"
    export_coco_cvat_roundtrip(samples, exp_dir)
    coco_json = exp_dir / "annotations_coco_cvat.json"

    def _mock_adapter(src_json: Path, _name: str, out_dir: Path) -> dict:
        out_dir.mkdir(parents=True, exist_ok=True)
        payload = json.loads(src_json.read_text(encoding="utf-8"))
        (out_dir / "reimported.json").write_text(json.dumps(payload), encoding="utf-8")
        return payload

    fo_ok, fo_errs, _ = run_live_fiftyone_roundtrip(
        coco_json, samples, tmp_path / "fo_out", runner=_mock_adapter
    )
    assert fo_ok is True
    assert fo_errs == []

    cvat_ok, cvat_errs, _ = run_live_cvat_roundtrip(
        coco_json, samples, tmp_path / "cvat_out", runner=_mock_adapter
    )
    assert cvat_ok is True
    assert cvat_errs == []


def test_lineage_contract_rejects_mutated_pts_or_playback_ref(tmp_path: Path) -> None:
    samples = _make_nonzero_samples(tmp_path)
    exp_dir = tmp_path / "export"
    export_coco_cvat_roundtrip(samples, exp_dir)
    payload = json.loads((exp_dir / "annotations_coco_cvat.json").read_text(encoding="utf-8"))

    payload["images"][0]["frameflux_lineage"]["origin_pts_us"] = 0
    payload["images"][0]["frameflux_lineage"]["playback_ref"] = "/api/v1/recordings/wrong/frame"
    ok, errors = verify_lineage_roundtrip_contract(payload, samples)
    assert ok is False
    assert any("origin_pts_us mismatch" in err for err in errors)
    assert any("playback_ref mismatch" in err for err in errors)


def test_verify_op2_live_tools_cli_check_mode(tmp_path: Path) -> None:
    out_file = tmp_path / "readiness.json"
    rc = verify_cli_main(["--mode", "check", "--output", str(out_file)])
    assert rc == 0
    data = json.loads(out_file.read_text(encoding="utf-8"))
    assert "readiness" in data
    assert data["readiness"]["local_json_roundtrip_only"] is True


def test_verify_op2_live_tools_cli_tool_fiftyone_requires_live(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FIFTYONE_DATABASE_URI", raising=False)
    monkeypatch.delenv("FIFTYONE_SERVER_URI", raising=False)
    out_file = tmp_path / "fo_only.json"
    rc = verify_cli_main(["--mode", "roundtrip", "--tool", "fiftyone", "--output", str(out_file)])
    assert rc == 2
    data = json.loads(out_file.read_text(encoding="utf-8"))
    assert "error" in data
