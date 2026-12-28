"""Bounded K.1 (Warehouse_027) held-out input, lineage, and detector readiness validator."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import uuid
from pathlib import Path
from typing import Any

import yaml

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

try:
    from backend.app.streams.zones import compute_geometry_sha256
except ImportError:
    def compute_geometry_sha256(
        *,
        kind: str,
        points: list[dict[str, float]],
        classes: list[str],
        min_dwell_ms: int,
        confirm_samples: int,
        anchor_policy: str,
        boundary_policy: str,
        enabled: bool,
    ) -> str:
        """Fallback deterministic SHA-256 digest when backend DB deps are absent."""
        payload = {
            "kind": kind,
            "points": points,
            "classes": classes,
            "min_dwell_ms": min_dwell_ms,
            "confirm_samples": confirm_samples,
            "anchor_policy": anchor_policy,
            "boundary_policy": boundary_policy,
            "enabled": enabled,
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()
from benchmarks.warehouse_eval import (  # noqa: E402
    DEFAULT_SPLITS_PATH,
    DEFAULT_TAXONOMY_PATH,
    evaluate_ml6_manifest,
    load_canonical_labels,
    load_split_manifest,
    validate_ml6_sequence,
)

DEFAULT_DETECTOR_RELEASE_PATH = Path("ml/registry/detector_release.yaml")
DEFAULT_FIXTURE_MANIFEST_PATH = Path("tests/fixtures/warehouse/manifest.json")

VALID_EXCLUDED_REASONS = frozenset(
    {"ambiguous_occlusion", "corrupt_frame", "privacy_mask", "archive_gap"}
)
RELEASE_ID_RE = re.compile(r"^frameflux-detector-[a-z0-9._-]+$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

# Known non-test groups from splits.json and C-dataset-decision.md
DISALLOWED_HELDOUT_GROUPS = frozenset(
    {
        "grp_taltech_cam1",
        "grp_smartspaces_026_cam0",
        "grp_synthetic_marker",
        "grp_smartspaces_017",
        "grp_smartspaces_018",
        "grp_smartspaces_019",
        "grp_smartspaces_022",
    }
)

DISALLOWED_FACILITY_TOKENS = (
    "warehouse_017",
    "warehouse_018",
    "warehouse_019",
    "warehouse_022",
    "warehouse_026",
    "taltech",
    "imageai-traffic-demo",
)

# Warehouse_026 companion cameras (non-independent from val grp_smartspaces_026_cam0)
WAREHOUSE_026_SHA256_PREFIXES = (
    "83ed232a",  # Camera_0000.mp4 (frozen in val)
    "dd37e801",  # Camera_0001.mp4
    "abe39e20",  # Camera_0002.mp4
    "9051adb9",  # Camera_0003.mp4
)

# Cosmos Transfer 2.5 augmentation pairs that must never be split across splits
CT25_AUGMENTATION_PAIRS: tuple[tuple[str, str], ...] = (
    ("warehouse_000", "warehouse_001"),
    ("warehouse_002", "warehouse_003"),
    ("warehouse_004", "warehouse_005"),
    ("warehouse_006", "warehouse_007"),
    ("warehouse_020", "warehouse_021"),
    ("warehouse_023", "warehouse_024"),
)


def _is_valid_uuid(value: object) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


def _sequence_text_blob(seq: dict[str, Any]) -> str:
    parts = [
        str(seq.get("recording_group") or ""),
        str(seq.get("fixture_id") or ""),
        str(seq.get("source_uri") or ""),
        str(seq.get("source_path") or ""),
        str(seq.get("video_path") or ""),
        str(seq.get("facility_id") or ""),
    ]
    return " ".join(parts).lower()


def _check_ct25_sibling_disjointness(
    seq_blobs: list[tuple[str, str, str]],
    splits_manifest: dict[str, Any] | None,
) -> list[dict[str, str]]:
    """Detect CT2.5 augmentation siblings split across splits or leaked into held-out test."""
    errors: list[dict[str, str]] = []
    # Map each CT2.5 token to splits seen in splits_manifest + incoming sequences
    token_splits: dict[str, set[str]] = {}
    if splits_manifest is not None:
        for split_name, info in splits_manifest.get("splits", {}).items():
            text = " ".join(
                [*(info.get("recording_groups") or []), *(info.get("fixture_ids") or [])]
            ).lower()
            for a, b in CT25_AUGMENTATION_PAIRS:
                if a in text:
                    token_splits.setdefault(a, set()).add(split_name)
                if b in text:
                    token_splits.setdefault(b, set()).add(split_name)

    for rec_id, split_name, blob in seq_blobs:
        for a, b in CT25_AUGMENTATION_PAIRS:
            matched = [tok for tok in (a, b) if tok in blob]
            if not matched:
                continue
            for tok in matched:
                token_splits.setdefault(tok, set()).add(split_name)
            sibling_splits = token_splits.get(a, set()) | token_splits.get(b, set())
            if len(sibling_splits) > 1 or any(s != "test" for s in sibling_splits):
                errors.append(
                    {
                        "kind": "disjointness",
                        "id": rec_id,
                        "reason": "ct25_augmentation_sibling_leakage",
                        "details": (
                            f"CT2.5 augmentation pair ({a}, {b}) overlaps non-test split(s): "
                            f"{sorted(sibling_splits)}"
                        ),
                    }
                )
    return errors


def validate_k1_heldout_manifest(
    manifest: dict[str, Any] | list[dict[str, Any]],
    *,
    allowed_labels: frozenset[str] | None = None,
    splits_manifest: dict[str, Any] | None = None,
    fixture_manifest: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate an incoming K.1 (Warehouse_027) manifest & ml6_sequence_v1 packet."""
    errors: list[dict[str, str]] = []
    packet_reviewed: bool | None = None
    packet_annotation_rev: str | None = None

    if isinstance(manifest, dict) and "sequences" in manifest:
        if manifest.get("schema_version") != 1:
            errors.append(
                {
                    "kind": "packet",
                    "id": "manifest",
                    "reason": "unsupported_schema_version",
                    "details": f"Expected packet schema_version=1, got {manifest.get('schema_version')!r}",
                }
            )
        if manifest.get("contract") != "ml6_sequence_v1":
            errors.append(
                {
                    "kind": "packet",
                    "id": "manifest",
                    "reason": "invalid_contract",
                    "details": f"Expected contract='ml6_sequence_v1', got {manifest.get('contract')!r}",
                }
            )
        raw_rev = manifest.get("annotation_revision")
        if not isinstance(raw_rev, str) or not raw_rev.strip():
            errors.append(
                {
                    "kind": "packet",
                    "id": "manifest",
                    "reason": "missing_annotation_revision",
                    "details": "Packet missing non-empty annotation_revision",
                }
            )
        else:
            packet_annotation_rev = raw_rev
        if "reviewed" in manifest:
            raw_reviewed = manifest.get("reviewed")
            if raw_reviewed is not True:
                errors.append(
                    {
                        "kind": "packet",
                        "id": "manifest",
                        "reason": "unreviewed_annotations",
                        "details": f"Held-out packet requires reviewed=true, got {raw_reviewed!r}",
                    }
                )
            packet_reviewed = raw_reviewed is True
        sequences = manifest.get("sequences")
        if not isinstance(sequences, list) or len(sequences) == 0:
            errors.append(
                {
                    "kind": "packet",
                    "id": "manifest",
                    "reason": "empty_sequences",
                    "details": "Held-out packet must contain at least one sequence",
                }
            )
            sequences = []
    elif isinstance(manifest, list):
        sequences = manifest
        if not sequences:
            errors.append(
                {
                    "kind": "packet",
                    "id": "manifest",
                    "reason": "empty_sequences",
                    "details": "Held-out manifest list must contain at least one sequence",
                }
            )
    elif isinstance(manifest, dict):
        sequences = [manifest]
    else:
        return {
            "valid": False,
            "sequence_count": 0,
            "error_count": 1,
            "errors": [
                {
                    "kind": "packet",
                    "id": "manifest",
                    "reason": "invalid_manifest_type",
                    "details": f"Expected dict or list, got {type(manifest).__name__}",
                }
            ],
            "recording_ids": [],
        }

    known_non_test_shas: set[str] = set()
    if fixture_manifest is not None:
        for fix in fixture_manifest.get("fixtures", []):
            if fix.get("split") != "test" and isinstance(fix.get("sha256"), str):
                known_non_test_shas.add(fix["sha256"].lower())

    group_to_splits: dict[str, set[str]] = {}
    if splits_manifest is not None:
        for s_name, s_info in splits_manifest.get("splits", {}).items():
            for grp in s_info.get("recording_groups", []):
                group_to_splits.setdefault(grp, set()).add(s_name)

    seen_recording_ids: set[str] = set()
    seen_shas: set[str] = set()
    recording_ids: list[str] = []
    seq_blobs: list[tuple[str, str, str]] = []

    for idx, seq in enumerate(sequences):
        rec_id = str(seq.get("recording_id") or f"seq-{idx}")
        recording_ids.append(rec_id)

        # Base ML.6 contract validation
        base_errors = validate_ml6_sequence(
            seq,
            allowed_labels=allowed_labels,
            splits_manifest=splits_manifest,
        )
        errors.extend(base_errors)

        # Strict UUID lineage checks
        for id_field in ("source_id", "recording_id", "epoch_id"):
            if not _is_valid_uuid(seq.get(id_field)):
                errors.append(
                    {
                        "kind": "lineage",
                        "id": rec_id,
                        "reason": "invalid_lineage_uuid",
                        "details": f"{id_field} must be a valid UUID, got {seq.get(id_field)!r}",
                    }
                )

        if rec_id in seen_recording_ids:
            errors.append(
                {
                    "kind": "lineage",
                    "id": rec_id,
                    "reason": "duplicate_recording_id",
                    "details": f"Duplicate recording_id {rec_id!r} in held-out manifest",
                }
            )
        seen_recording_ids.add(rec_id)

        # Source SHA-256 check
        src_sha = seq.get("source_sha256")
        if not isinstance(src_sha, str) or not SHA256_RE.match(src_sha.lower()):
            errors.append(
                {
                    "kind": "lineage",
                    "id": rec_id,
                    "reason": "invalid_source_sha256",
                    "details": f"source_sha256 must be 64-char hex, got {src_sha!r}",
                }
            )
        else:
            sha_low = src_sha.lower()
            if sha_low in seen_shas:
                errors.append(
                    {
                        "kind": "lineage",
                        "id": rec_id,
                        "reason": "duplicate_source_sha256",
                        "details": f"Duplicate source_sha256 {sha_low}",
                    }
                )
            seen_shas.add(sha_low)
            if sha_low in known_non_test_shas or any(
                sha_low.startswith(prefix) for prefix in WAREHOUSE_026_SHA256_PREFIXES
            ):
                errors.append(
                    {
                        "kind": "disjointness",
                        "id": rec_id,
                        "reason": "source_sha256_split_leakage",
                        "details": f"source_sha256 {sha_low} matches non-test/Warehouse_026 asset",
                    }
                )

        # Explicit origin_pts_us and non-empty frames required for K.1 held-out
        origin_pts = seq.get("origin_pts_us")
        if isinstance(origin_pts, bool) or not isinstance(origin_pts, int):
            errors.append(
                {
                    "kind": "timestamp",
                    "id": rec_id,
                    "reason": "missing_origin_pts_us",
                    "details": f"K.1 sequence requires integer origin_pts_us, got {origin_pts!r}",
                }
            )
        if not seq.get("frames"):
            errors.append(
                {
                    "kind": "sequence",
                    "id": rec_id,
                    "reason": "empty_frames",
                    "details": "K.1 sequence must contain at least one labeled frame",
                }
            )

        # Annotation revision & human-review gate
        ann_rev = seq.get("annotation_revision") or packet_annotation_rev
        if not isinstance(ann_rev, str) or not ann_rev.strip():
            errors.append(
                {
                    "kind": "review",
                    "id": rec_id,
                    "reason": "missing_annotation_revision",
                    "details": "Sequence missing non-empty annotation_revision",
                }
            )
        seq_reviewed = seq.get("reviewed") if "reviewed" in seq else packet_reviewed
        if seq_reviewed is not True:
            errors.append(
                {
                    "kind": "review",
                    "id": rec_id,
                    "reason": "unreviewed_annotations",
                    "details": f"K.1 held-out sequence requires reviewed=true, got {seq_reviewed!r}",
                }
            )

        # Strict held-out split & disjointness checks
        split = seq.get("split")
        if split != "test":
            errors.append(
                {
                    "kind": "disjointness",
                    "id": rec_id,
                    "reason": "invalid_heldout_split",
                    "details": f"K.1 held-out sequence must have split='test', got {split!r}",
                }
            )

        rec_group = seq.get("recording_group")
        if not isinstance(rec_group, str) or not rec_group.strip():
            errors.append(
                {
                    "kind": "disjointness",
                    "id": rec_id,
                    "reason": "missing_recording_group",
                    "details": "K.1 sequence missing non-empty recording_group",
                }
            )
        else:
            if rec_group in DISALLOWED_HELDOUT_GROUPS:
                errors.append(
                    {
                        "kind": "disjointness",
                        "id": rec_id,
                        "reason": "disallowed_non_test_group",
                        "details": f"recording_group={rec_group!r} belongs to train/val/dev/synthetic_mechanics",
                    }
                )
            assigned = group_to_splits.get(rec_group, set())
            non_test_assigned = {s for s in assigned if s != "test"}
            if non_test_assigned:
                errors.append(
                    {
                        "kind": "disjointness",
                        "id": rec_id,
                        "reason": "group_overlap_with_non_test_split",
                        "details": f"recording_group={rec_group!r} already assigned to {sorted(non_test_assigned)}",
                    }
                )

        blob = _sequence_text_blob(seq)
        seq_blobs.append((rec_id, str(split or ""), blob))
        for token in DISALLOWED_FACILITY_TOKENS:
            if token in blob:
                errors.append(
                    {
                        "kind": "disjointness",
                        "id": rec_id,
                        "reason": "disallowed_facility_leakage",
                        "details": f"Sequence metadata references non-test facility/asset {token!r}",
                    }
                )

        # Zone geometry_sha256 & excluded_intervals reason checks
        for z_idx, zone in enumerate(seq.get("zones", [])):
            zid = str(zone.get("zone_id") or zone.get("geometry_id") or z_idx)
            gsha = zone.get("geometry_sha256")
            if not isinstance(gsha, str) or not gsha.strip():
                errors.append(
                    {
                        "kind": "zone",
                        "id": zid,
                        "reason": "missing_geometry_sha256",
                        "details": f"Zone {zid!r} missing geometry_sha256",
                    }
                )
            elif "points" in zone and "kind" in zone:
                expected_sha = compute_geometry_sha256(
                    kind=zone["kind"],
                    points=zone["points"],
                    classes=zone.get("classes", []),
                    min_dwell_ms=zone.get("min_dwell_ms", 0),
                    confirm_samples=zone.get("confirm_samples", 1),
                    anchor_policy=zone.get("anchor_policy", "bottom_center"),
                    boundary_policy=zone.get("boundary_policy", "inclusive"),
                    enabled=zone.get("enabled", True),
                )
                if gsha != expected_sha:
                    errors.append(
                        {
                            "kind": "zone",
                            "id": zid,
                            "reason": "geometry_sha256_mismatch",
                            "details": f"Zone {zid!r} geometry_sha256={gsha} != computed {expected_sha}",
                        }
                    )

        duration_us = seq.get("duration_us")
        for iv_idx, iv in enumerate(seq.get("excluded_intervals", [])):
            reason = iv.get("reason")
            if reason not in VALID_EXCLUDED_REASONS:
                errors.append(
                    {
                        "kind": "excluded_interval",
                        "id": str(iv_idx),
                        "reason": "invalid_excluded_interval_reason",
                        "details": f"reason={reason!r} not in {sorted(VALID_EXCLUDED_REASONS)}",
                    }
                )
            s_us = iv.get("start_offset_us")
            e_us = iv.get("end_offset_us")
            if (
                isinstance(duration_us, int)
                and isinstance(s_us, int)
                and isinstance(e_us, int)
                and (s_us < 0 or e_us > duration_us)
            ):
                errors.append(
                    {
                        "kind": "excluded_interval",
                        "id": str(iv_idx),
                        "reason": "excluded_interval_out_of_bounds",
                        "details": f"[{s_us}, {e_us}) outside [0, {duration_us}]",
                    }
                )

    errors.extend(_check_ct25_sibling_disjointness(seq_blobs, splits_manifest))

    return {
        "valid": len(errors) == 0,
        "sequence_count": len(sequences),
        "error_count": len(errors),
        "errors": errors,
        "recording_ids": recording_ids,
    }


def validate_detector_readiness(
    release_manifest: dict[str, Any],
    *,
    candidate_section: str = "champion",
    repo_root: Path = _REPO_ROOT,
    predictions_by_recording: dict[str, dict[str, Any]] | None = None,
    expected_recording_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Validate detector release ID, non-quarantined status, artifact checksums, and predictions."""
    errors: list[dict[str, str]] = []
    missing_artifacts: list[str] = []

    release_id = release_manifest.get("release_id")
    if not isinstance(release_id, str) or not RELEASE_ID_RE.match(release_id):
        errors.append(
            {
                "kind": "detector",
                "id": "release_id",
                "reason": "invalid_detector_release_id",
                "details": f"release_id must match frameflux-detector-*, got {release_id!r}",
            }
        )

    entry = release_manifest.get(candidate_section)
    if not isinstance(entry, dict):
        errors.append(
            {
                "kind": "detector",
                "id": candidate_section,
                "reason": "missing_candidate_section",
                "details": f"Candidate section {candidate_section!r} not found in release manifest",
            }
        )
        entry = {}

    approval = str(entry.get("approval_status") or "")
    license_str = str(entry.get("license") or "")
    model_id = str(entry.get("model_id") or "")
    if (
        candidate_section == "quarantined_benchmark_only"
        or "quarantined" in approval.lower()
        or "agpl" in license_str.lower()
        or model_id == "warehouse-loco"
    ):
        errors.append(
            {
                "kind": "detector",
                "id": model_id or candidate_section,
                "reason": "quarantined_detector_candidate",
                "details": "Quarantined/AGPL benchmark-only models cannot be used for held-out S2/S3 evaluation",
            }
        )

    artifacts = entry.get("artifacts")
    verified_checksums: dict[str, str] = {}
    if not isinstance(artifacts, dict) or not artifacts:
        errors.append(
            {
                "kind": "detector",
                "id": model_id or candidate_section,
                "reason": "missing_detector_artifacts",
                "details": "Candidate entry must declare artifacts with sha256 checksums",
            }
        )
    else:
        for art_name, art_info in artifacts.items():
            if not isinstance(art_info, dict):
                continue
            expected_sha = art_info.get("sha256")
            if not isinstance(expected_sha, str) or not SHA256_RE.match(expected_sha.lower()):
                errors.append(
                    {
                        "kind": "detector_artifact",
                        "id": art_name,
                        "reason": "invalid_artifact_sha256",
                        "details": f"Artifact {art_name!r} has invalid sha256: {expected_sha!r}",
                    }
                )
                continue
            rel_path = art_info.get("path")
            if isinstance(rel_path, str) and rel_path.strip():
                art_path = repo_root / rel_path
                if not art_path.is_file():
                    missing_artifacts.append(rel_path)
                else:
                    actual_sha = hashlib.sha256(art_path.read_bytes()).hexdigest()
                    if actual_sha != expected_sha.lower():
                        errors.append(
                            {
                                "kind": "detector_artifact",
                                "id": art_name,
                                "reason": "artifact_checksum_mismatch",
                                "details": f"{rel_path}: expected {expected_sha}, got {actual_sha}",
                            }
                        )
                    else:
                        verified_checksums[art_name] = actual_sha
            else:
                verified_checksums[art_name] = expected_sha.lower()

    if predictions_by_recording is not None:
        target_ids = expected_recording_ids or list(predictions_by_recording.keys())
        for rec_id in target_ids:
            if rec_id not in predictions_by_recording:
                errors.append(
                    {
                        "kind": "predictions",
                        "id": rec_id,
                        "reason": "missing_predictions_for_recording",
                        "details": f"Predictions missing for recording_id={rec_id!r}",
                    }
                )
                continue
            pred_rec = predictions_by_recording[rec_id]
            pred_rel = pred_rec.get("detector_release_id")
            if not isinstance(pred_rel, str) or not RELEASE_ID_RE.match(pred_rel):
                errors.append(
                    {
                        "kind": "predictions",
                        "id": rec_id,
                        "reason": "invalid_prediction_detector_release_id",
                        "details": f"detector_release_id must match frameflux-detector-*, got {pred_rel!r}",
                    }
                )
            elif isinstance(release_id, str) and RELEASE_ID_RE.match(release_id) and pred_rel != release_id:
                errors.append(
                    {
                        "kind": "predictions",
                        "id": rec_id,
                        "reason": "detector_release_id_mismatch",
                        "details": f"Prediction detector_release_id={pred_rel!r} != {release_id!r}",
                    }
                )
            t_hash = pred_rec.get("tracker_config_hash")
            if not isinstance(t_hash, str) or not SHA256_RE.match(t_hash.lower()):
                errors.append(
                    {
                        "kind": "predictions",
                        "id": rec_id,
                        "reason": "invalid_tracker_config_hash",
                        "details": f"tracker_config_hash must be 64-char hex, got {t_hash!r}",
                    }
                )

    return {
        "ready": len(errors) == 0 and len(missing_artifacts) == 0,
        "valid": len(errors) == 0,
        "release_id": release_id,
        "candidate_section": candidate_section,
        "model_id": model_id,
        "verified_checksums": verified_checksums,
        "missing_artifacts": missing_artifacts,
        "error_count": len(errors),
        "errors": errors,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=None, help="Path to K.1 ml6_sequence_v1 manifest JSON")
    parser.add_argument("--predictions", type=Path, default=None, help="Path to K.1 predictions JSON")
    parser.add_argument("--splits", type=Path, default=DEFAULT_SPLITS_PATH)
    parser.add_argument("--taxonomy", type=Path, default=DEFAULT_TAXONOMY_PATH)
    parser.add_argument("--detector-release", type=Path, default=DEFAULT_DETECTOR_RELEASE_PATH)
    parser.add_argument(
        "--candidate-section",
        default="champion",
        choices=("champion", "opt_in_candidate", "quarantined_benchmark_only"),
    )
    parser.add_argument("--require-ready", action="store_true", help="Exit 1 if any inputs/artifacts are missing")
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON report output path")
    args = parser.parse_args()

    allowed_labels = load_canonical_labels(args.taxonomy) if args.taxonomy.exists() else None
    splits_manifest = load_split_manifest(args.splits) if args.splits.exists() else None
    fixture_manifest = (
        json.loads(DEFAULT_FIXTURE_MANIFEST_PATH.read_text(encoding="utf-8"))
        if DEFAULT_FIXTURE_MANIFEST_PATH.exists()
        else None
    )
    release_manifest = (
        yaml.safe_load(args.detector_release.read_text(encoding="utf-8"))
        if args.detector_release.exists()
        else {}
    )

    missing_inputs: list[str] = []
    manifest_report: dict[str, Any] | None = None
    manifest_data: dict[str, Any] | list[dict[str, Any]] | None = None
    if args.manifest is None:
        missing_inputs.append("ml/datasets/labels/k1_heldout_test_v1.json (not provided)")
    elif not args.manifest.exists():
        missing_inputs.append(str(args.manifest))
    else:
        manifest_data = json.loads(args.manifest.read_text(encoding="utf-8"))
        manifest_report = validate_k1_heldout_manifest(
            manifest_data,
            allowed_labels=allowed_labels,
            splits_manifest=splits_manifest,
            fixture_manifest=fixture_manifest,
        )

    preds_data: dict[str, dict[str, Any]] | None = None
    if args.predictions is None:
        missing_inputs.append("reports/ML.6/k1_heldout_predictions.json (not provided)")
    elif not args.predictions.exists():
        missing_inputs.append(str(args.predictions))
    else:
        preds_data = json.loads(args.predictions.read_text(encoding="utf-8"))

    detector_report = validate_detector_readiness(
        release_manifest,
        candidate_section=args.candidate_section,
        predictions_by_recording=preds_data,
        expected_recording_ids=manifest_report["recording_ids"] if manifest_report else None,
    )

    eval_summary: dict[str, Any] | None = None
    if manifest_data is not None and preds_data is not None and manifest_report and manifest_report["valid"]:
        eval_summary = evaluate_ml6_manifest(
            manifest_data,
            preds_data,
            allowed_labels=allowed_labels,
            splits_manifest=splits_manifest,
            strict=False,
        )

    report = {
        "schema_version": 1,
        "ready_for_heldout_run": (
            len(missing_inputs) == 0
            and bool(manifest_report and manifest_report["valid"])
            and detector_report["ready"]
        ),
        "missing_inputs": missing_inputs,
        "manifest_validation": manifest_report,
        "detector_readiness": detector_report,
        "eval_summary": eval_summary,
    }

    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print(json.dumps(report, indent=2))
    has_errors = bool(
        (manifest_report and not manifest_report["valid"]) or not detector_report["valid"]
    )
    if has_errors or (args.require_ready and not report["ready_for_heldout_run"]):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
