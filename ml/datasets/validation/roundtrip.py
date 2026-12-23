"""OP.2 DVC-layout remote push/pull/restore and FiftyOne/CVAT annotation roundtrip."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from backend.app.media.archive import compute_sha256
from ml.datasets.preprocessing.extract import ExtractedSample
from vision.contracts import EventType

ML6_TRAJECTORY_EVENT_LABELS: tuple[str, ...] = (
    EventType.OBJECT_APPEARED.value,
    EventType.OBJECT_VISIBILITY_LOST.value,
    EventType.OBJECT_ENTERED_ZONE.value,
    EventType.OBJECT_EXITED_ZONE.value,
    EventType.OBJECT_CROSSED_LINE.value,
    EventType.OBJECT_COUNT_CHANGED.value,
    EventType.OBJECT_STATIONARY.value,
    EventType.OBJECT_MOVEMENT_RESUMED.value,
    EventType.SCENE_ACTIVITY_CHANGED.value,
)


@dataclass(frozen=True, slots=True)
class CorpusEntry:
    """Deterministic dataset corpus entry."""

    fixture_id: str
    rel_path: str
    sha256: str
    byte_size: int
    split: str
    recording_group: str


@dataclass(frozen=True, slots=True)
class RoundtripReport:
    """Verification report for OP.2 DVC/FiftyOne/CVAT roundtrip."""

    tools_available: dict[str, bool]
    corpus_count: int
    manifest_sha256: str
    pushed_objects: int
    restored_objects: int
    checksum_mismatches: int
    annotation_samples_exported: int
    annotation_samples_reimported: int
    revision_preserved: bool
    pts_lineage_preserved: bool
    passed: bool


def detect_mlops_tools() -> dict[str, bool]:
    """Check whether external DVC, FiftyOne, and CVAT SDK/CLI tools are available."""
    return {
        "dvc_cli": shutil.which("dvc") is not None,
        "dvc_pkg": importlib.util.find_spec("dvc") is not None,
        "fiftyone_pkg": importlib.util.find_spec("fiftyone") is not None,
        "cvat_sdk_pkg": importlib.util.find_spec("cvat_sdk") is not None,
    }


def build_deterministic_corpus_manifest(manifest_path: Path) -> tuple[list[CorpusEntry], str]:
    """Build a deterministic sorted corpus manifest for locally provisioned approved fixtures."""
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries: list[CorpusEntry] = []
    for f in sorted(raw["fixtures"], key=lambda x: x["id"]):
        p = Path(f["local_path"])
        if not p.is_file():
            continue
        digest = compute_sha256(p)
        if f.get("sha256") and digest != f["sha256"]:
            raise ValueError(f"Checksum mismatch for {f['id']}: {digest} != {f['sha256']}")
        entries.append(
            CorpusEntry(
                fixture_id=f["id"],
                rel_path=p.as_posix(),
                sha256=digest,
                byte_size=p.stat().st_size,
                split=f["split"],
                recording_group=f["recording_group"],
            )
        )
    serialized = json.dumps([asdict(e) for e in entries], sort_keys=True, indent=2)
    return entries, hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def dvc_remote_push_pull_restore(
    entries: list[CorpusEntry],
    *,
    remote_dir: Path,
    restore_dir: Path,
) -> tuple[int, int, int]:
    """Push content-addressed objects to a local DVC-layout remote, then pull/restore and verify SHA-256."""
    remote_dir.mkdir(parents=True, exist_ok=True)
    restore_dir.mkdir(parents=True, exist_ok=True)

    pushed = 0
    for e in entries:
        src = Path(e.rel_path)
        obj_path = remote_dir / e.sha256[:2] / e.sha256[2:]
        obj_path.parent.mkdir(parents=True, exist_ok=True)
        if not obj_path.is_file():
            shutil.copy2(src, obj_path)
        pushed += 1

    restored = 0
    mismatches = 0
    for e in entries:
        obj_path = remote_dir / e.sha256[:2] / e.sha256[2:]
        dest = restore_dir / e.fixture_id / Path(e.rel_path).name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(obj_path, dest)
        if compute_sha256(dest) != e.sha256:
            mismatches += 1
        restored += 1

    return pushed, restored, mismatches


def export_coco_cvat_roundtrip(
    samples: list[ExtractedSample],
    export_dir: Path,
) -> tuple[int, int, bool]:
    """Export COCO + FiftyOne/CVAT-compatible annotation manifest and verify immutable re-import."""
    export_dir.mkdir(parents=True, exist_ok=True)
    images = []
    annotations = []
    for idx, s in enumerate(samples, 1):
        images.append(
            {
                "id": idx,
                "file_name": f"{s.source_id}/{idx:04d}.jpg",
                "width": s.width,
                "height": s.height,
                "frameflux_lineage": {
                    "sample_id": s.sample_id,
                    "revision_id": s.revision_id,
                    "source_id": s.source_id,
                    "recording_id": s.recording_id,
                    "source_sha256": s.source_sha256,
                    "source_pts_us": s.source_pts_us,
                    "recording_offset_us": s.recording_offset_us,
                    "origin_pts_us": s.origin_pts_us,
                    "playback_ref": s.playback_ref,
                    "capture_at_utc": s.capture_at_utc,
                    "clock_quality": s.clock_quality,
                    "clock_basis": s.clock_basis,
                    "synthetic": s.synthetic,
                    "crop_transform": s.crop_transform,
                    "clip_start_us": s.clip_start_us,
                    "clip_end_us": s.clip_end_us,
                    "split": s.split,
                    "recording_group": s.recording_group,
                    "trajectory_labels": s.trajectory_labels,
                },
            }
        )
        for ann in s.coco_annotations:
            annotations.append({"id": len(annotations) + 1, "image_id": idx, **ann})

    coco_payload: dict[str, Any] = {
        "info": {
            "description": "FrameFlux OP.2 / ML.3 COCO + CVAT Roundtrip",
            "version": "1.1",
            "ml6_event_labels": list(ML6_TRAJECTORY_EVENT_LABELS),
        },
        "images": images,
        "annotations": annotations,
        "categories": [
            {"id": 0, "name": "forklift"},
            {"id": 1, "name": "pallet"},
            {"id": 2, "name": "pallet_truck"},
            {"id": 3, "name": "box"},
            {"id": 4, "name": "container"},
            {"id": 5, "name": "stillage"},
            {"id": 6, "name": "person"},
            {"id": 7, "name": "truck"},
            {"id": 8, "name": "van"},
            {"id": 9, "name": "trolley"},
        ],
    }
    coco_file = export_dir / "annotations_coco_cvat.json"
    coco_file.write_text(json.dumps(coco_payload, sort_keys=True, indent=2), encoding="utf-8")

    reimported = json.loads(coco_file.read_text(encoding="utf-8"))
    reimp_lins = [img["frameflux_lineage"] for img in reimported["images"]]
    rev_and_id_ok = (
        [s.revision_id for s in samples] == [lin["revision_id"] for lin in reimp_lins]
        and [s.recording_id for s in samples] == [lin["recording_id"] for lin in reimp_lins]
    )
    pts_ok = (
        [s.source_pts_us for s in samples] == [lin["source_pts_us"] for lin in reimp_lins]
        and [s.recording_offset_us for s in samples] == [lin["recording_offset_us"] for lin in reimp_lins]
        and [s.origin_pts_us for s in samples] == [lin["origin_pts_us"] for lin in reimp_lins]
        and all(
            lin["source_pts_us"] == lin["origin_pts_us"] + lin["recording_offset_us"]
            for lin in reimp_lins
        )
    )
    return len(images), len(reimported["images"]), (rev_and_id_ok and pts_ok)


def run_op2_roundtrip(
    manifest_path: Path,
    samples: list[ExtractedSample],
    work_dir: Path,
) -> RoundtripReport:
    """Run deterministic corpus manifest, local DVC-layout push/pull/restore, and COCO/CVAT roundtrip."""
    tools = detect_mlops_tools()
    entries, man_sha = build_deterministic_corpus_manifest(manifest_path)
    pushed, restored, mismatches = dvc_remote_push_pull_restore(
        entries,
        remote_dir=work_dir / "dvc_remote",
        restore_dir=work_dir / "restored",
    )
    exp_n, reimp_n, rev_ok = export_coco_cvat_roundtrip(samples, work_dir / "annotations")
    return RoundtripReport(
        tools_available=tools,
        corpus_count=len(entries),
        manifest_sha256=man_sha,
        pushed_objects=pushed,
        restored_objects=restored,
        checksum_mismatches=mismatches,
        annotation_samples_exported=exp_n,
        annotation_samples_reimported=reimp_n,
        revision_preserved=rev_ok,
        pts_lineage_preserved=rev_ok,
        passed=(len(entries) > 0 and mismatches == 0 and exp_n == reimp_n and rev_ok),
    )
