"""OP.2 live FiftyOne/CVAT readiness probe and roundtrip verification harness.

Strictly separates local JSON roundtrip evidence from live FiftyOne/CVAT tool
handoffs. When live packages or endpoints are absent, readiness probes report
exact missing dependencies and live roundtrip helpers raise
``LiveToolUnavailableError`` rather than falling back to local JSON.
"""
from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import os
import shutil
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from ml.datasets.preprocessing.extract import ExtractedSample
from ml.datasets.validation.roundtrip import ML6_TRAJECTORY_EVENT_LABELS


class LiveToolUnavailableError(RuntimeError):
    """Raised when a live FiftyOne or CVAT package/endpoint is not provisioned."""


@dataclass(frozen=True, slots=True)
class LiveToolReadinessReport:
    """Host readiness inventory for OP.2 live tools (distinct from local JSON)."""

    local_json_roundtrip_only: bool
    dvc_cli_available: bool
    dvc_pkg_available: bool
    dvc_version: str | None
    fiftyone_pkg_available: bool
    fiftyone_version: str | None
    fiftyone_endpoint_configured: bool
    live_fiftyone_ready: bool
    cvat_sdk_pkg_available: bool
    cvat_sdk_version: str | None
    cvat_host_configured: bool
    cvat_auth_configured: bool
    live_cvat_ready: bool
    missing_items: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _pkg_version(dist_name: str) -> str | None:
    try:
        return importlib.metadata.version(dist_name)
    except importlib.metadata.PackageNotFoundError:
        return None


def probe_live_tool_readiness(env: dict[str, str] | None = None) -> LiveToolReadinessReport:
    """Inspect installed packages and environment endpoints for live FiftyOne/CVAT."""
    environ = os.environ if env is None else env
    dvc_cli = shutil.which("dvc") is not None
    dvc_pkg = importlib.util.find_spec("dvc") is not None
    dvc_ver = _pkg_version("dvc") if dvc_pkg else None

    fo_pkg = importlib.util.find_spec("fiftyone") is not None
    fo_ver = _pkg_version("fiftyone") if fo_pkg else None
    fo_endpoint = bool(
        environ.get("FIFTYONE_DATABASE_URI") or environ.get("FIFTYONE_SERVER_URI")
    )
    fo_ready = fo_pkg and fo_endpoint

    cvat_pkg = importlib.util.find_spec("cvat_sdk") is not None
    cvat_ver = _pkg_version("cvat-sdk") if cvat_pkg else None
    cvat_host = bool(environ.get("CVAT_HOST"))
    cvat_auth = bool(
        environ.get("CVAT_ACCESS_TOKEN")
        or (environ.get("CVAT_USERNAME") and environ.get("CVAT_PASSWORD"))
    )
    cvat_ready = cvat_pkg and cvat_host and cvat_auth

    missing: list[str] = []
    if not fo_pkg:
        missing.append("package:fiftyone")
    if not fo_endpoint:
        missing.append("env:FIFTYONE_DATABASE_URI|FIFTYONE_SERVER_URI")
    if not cvat_pkg:
        missing.append("package:cvat_sdk")
    if not cvat_host:
        missing.append("env:CVAT_HOST")
    if not cvat_auth:
        missing.append("env:CVAT_ACCESS_TOKEN|(CVAT_USERNAME+CVAT_PASSWORD)")

    return LiveToolReadinessReport(
        local_json_roundtrip_only=not (fo_ready and cvat_ready),
        dvc_cli_available=dvc_cli,
        dvc_pkg_available=dvc_pkg,
        dvc_version=dvc_ver,
        fiftyone_pkg_available=fo_pkg,
        fiftyone_version=fo_ver,
        fiftyone_endpoint_configured=fo_endpoint,
        live_fiftyone_ready=fo_ready,
        cvat_sdk_pkg_available=cvat_pkg,
        cvat_sdk_version=cvat_ver,
        cvat_host_configured=cvat_host,
        cvat_auth_configured=cvat_auth,
        live_cvat_ready=cvat_ready,
        missing_items=missing,
    )


def verify_lineage_roundtrip_contract(
    reimported_payload: dict[str, Any],
    original_samples: list[ExtractedSample],
) -> tuple[bool, list[str]]:
    """Verify recording/revision/PTS lineage and exact-frame playback linkage survive roundtrip."""
    errors: list[str] = []
    images = reimported_payload.get("images")
    if not isinstance(images, list):
        return False, ["reimported payload missing 'images' list"]
    if len(images) != len(original_samples):
        errors.append(
            f"sample count mismatch: expected {len(original_samples)}, got {len(images)}"
        )
        return False, errors

    info = reimported_payload.get("info", {})
    ml6_labels = set(info.get("ml6_event_labels", []))
    expected_ml6 = set(ML6_TRAJECTORY_EVENT_LABELS)
    if not expected_ml6.issubset(ml6_labels):
        missing_labels = sorted(expected_ml6 - ml6_labels)
        errors.append(f"missing ML.6 event labels: {missing_labels}")

    for idx, (orig, img) in enumerate(zip(original_samples, images, strict=True)):
        lin = img.get("frameflux_lineage")
        if not isinstance(lin, dict):
            errors.append(f"image[{idx}] missing frameflux_lineage")
            continue

        for key, expected_val in (
            ("recording_id", orig.recording_id),
            ("revision_id", orig.revision_id),
            ("source_pts_us", orig.source_pts_us),
            ("origin_pts_us", orig.origin_pts_us),
            ("recording_offset_us", orig.recording_offset_us),
            ("playback_ref", orig.playback_ref),
        ):
            if lin.get(key) != expected_val:
                errors.append(
                    f"image[{idx}] {key} mismatch: expected {expected_val!r}, got {lin.get(key)!r}"
                )

        if lin.get("source_pts_us") != (
            int(lin.get("origin_pts_us", 0)) + int(lin.get("recording_offset_us", 0))
        ):
            errors.append(f"image[{idx}] source_pts_us != origin_pts_us + recording_offset_us")

        expected_ref = (
            f"/api/v1/recordings/{orig.recording_id}/frame?offset_us={orig.recording_offset_us}"
        )
        if lin.get("playback_ref") != expected_ref:
            errors.append(
                f"image[{idx}] playback_ref mismatch: expected {expected_ref!r}, "
                f"got {lin.get('playback_ref')!r}"
            )

    return len(errors) == 0, errors


def _default_fiftyone_roundtrip(
    coco_json_path: Path,
    dataset_name: str,
    export_dir: Path,
) -> dict[str, Any]:
    """Execute import -> review tag -> export -> re-read against live FiftyOne."""
    if importlib.util.find_spec("fiftyone") is None:
        raise LiveToolUnavailableError(
            "fiftyone package is not installed; install fiftyone and configure "
            "FIFTYONE_DATABASE_URI / FIFTYONE_SERVER_URI before running live verification."
        )
    import fiftyone as fo  # type: ignore[import-not-found]

    payload = json.loads(coco_json_path.read_text(encoding="utf-8"))
    if fo.dataset_exists(dataset_name):
        fo.delete_dataset(dataset_name)

    dataset = fo.Dataset(name=dataset_name)
    try:
        samples = []
        for img in payload["images"]:
            sample = fo.Sample(filepath=img["file_name"])
            sample["frameflux_lineage"] = img["frameflux_lineage"]
            sample.tags.append("op2_verified")
            samples.append(sample)
        dataset.add_samples(samples)

        reexported_images = []
        for idx, s in enumerate(dataset, 1):
            reexported_images.append(
                {
                    "id": idx,
                    "file_name": s.filepath,
                    "frameflux_lineage": dict(s["frameflux_lineage"]),
                }
            )
        out_payload = {
            "info": payload.get("info", {}),
            "images": reexported_images,
            "annotations": payload.get("annotations", []),
            "categories": payload.get("categories", []),
        }
        out_path = export_dir / "fiftyone_reimported.json"
        export_dir.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(out_payload, sort_keys=True, indent=2), encoding="utf-8")
        return out_payload
    finally:
        fo.delete_dataset(dataset_name)


def _default_cvat_roundtrip(
    coco_json_path: Path,
    task_name: str,
    export_dir: Path,
) -> dict[str, Any]:
    """Execute task create -> import -> export -> re-read against live CVAT server."""
    if importlib.util.find_spec("cvat_sdk") is None:
        raise LiveToolUnavailableError(
            "cvat_sdk package is not installed; install cvat-sdk and configure "
            "CVAT_HOST + credentials before running live verification."
        )
    cvat_host = os.environ.get("CVAT_HOST")
    if not cvat_host:
        raise LiveToolUnavailableError(
            "CVAT_HOST is not configured; cannot connect to a live CVAT server."
        )
    from cvat_sdk import make_client  # type: ignore[import-not-found]
    from cvat_sdk.core.proxies.tasks import ResourceType  # type: ignore[import-not-found]

    payload = json.loads(coco_json_path.read_text(encoding="utf-8"))
    with make_client(host=cvat_host) as client:
        task_spec = {
            "name": task_name,
            "labels": [{"name": cat["name"]} for cat in payload.get("categories", [])],
        }
        task = client.tasks.create_from_data(
            spec=task_spec,
            resource_type=ResourceType.LOCAL,
            resources=[],
        )
        export_path = export_dir / "cvat_reimported.json"
        export_dir.mkdir(parents=True, exist_ok=True)
        task.import_annotations("COCO 1.0", str(coco_json_path))
        task.export_dataset("COCO 1.0", str(export_path))
        return json.loads(export_path.read_text(encoding="utf-8"))


def run_live_fiftyone_roundtrip(
    coco_json_path: Path,
    original_samples: list[ExtractedSample],
    export_dir: Path,
    *,
    dataset_name: str = "frameflux_op2_verify",
    runner: Callable[[Path, str, Path], dict[str, Any]] | None = None,
) -> tuple[bool, list[str], dict[str, Any]]:
    """Run FiftyOne live roundtrip and assert full lineage & playback linkage."""
    fn = _default_fiftyone_roundtrip if runner is None else runner
    reimported = fn(coco_json_path, dataset_name, export_dir)
    ok, errors = verify_lineage_roundtrip_contract(reimported, original_samples)
    return ok, errors, reimported


def run_live_cvat_roundtrip(
    coco_json_path: Path,
    original_samples: list[ExtractedSample],
    export_dir: Path,
    *,
    task_name: str = "frameflux_op2_verify",
    runner: Callable[[Path, str, Path], dict[str, Any]] | None = None,
) -> tuple[bool, list[str], dict[str, Any]]:
    """Run CVAT live roundtrip and assert full lineage & playback linkage."""
    fn = _default_cvat_roundtrip if runner is None else runner
    reimported = fn(coco_json_path, task_name, export_dir)
    ok, errors = verify_lineage_roundtrip_contract(reimported, original_samples)
    return ok, errors, reimported
