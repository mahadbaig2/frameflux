"""VL.1.2 Qwen3-VL smoke output validation with sampled frame ID bounds checking."""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from pydantic import BaseModel, Field


class SmokeEvent(BaseModel):
    """Single temporal event reported by the VLM smoke test."""

    event_type: Literal[
        "object_appeared",
        "object_entered_zone",
        "object_stationary",
        "scene_activity_changed",
        "other",
    ]
    description: str
    approximate_frame_indices: list[int] = Field(default_factory=list)


class VL1SmokeObservation(BaseModel):
    """Structured JSON schema expected from the VL.1.2 Qwen3-VL smoke run."""

    summary: str
    observed_classes: list[str]
    temporal_order_verified: bool
    events: list[SmokeEvent]


class VL1SmokeValidationResult(BaseModel):
    """Validation outcome separating JSON shape from sampled-frame reference validity."""

    schema_valid: bool
    frame_references_valid: bool
    parsed_output: dict[str, Any] | None = None
    validation_error: str | None = None
    out_of_range_frame_indices: list[int] = Field(default_factory=list)


def strip_markdown_json_fence(raw_output: str) -> str:
    """Strip optional outer markdown code fences around a JSON payload."""
    cleaned = raw_output.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`").strip()
        if cleaned.startswith("json"):
            cleaned = cleaned[4:].strip()
    return cleaned


def build_vl1_frame_manifest(
    sampled_frame_ids: Sequence[int],
    sampled_pts_us: Sequence[int],
) -> list[dict[str, int]]:
    """Build explicit sampled_frame_id -> pts_us entries for prompt and evidence export."""
    if len(sampled_frame_ids) != len(sampled_pts_us):
        raise ValueError(
            f"sampled_frame_ids ({len(sampled_frame_ids)}) and sampled_pts_us ({len(sampled_pts_us)}) must have equal length"
        )
    return [
        {"sampled_frame_id": int(fid), "pts_us": int(pts)}
        for fid, pts in zip(sampled_frame_ids, sampled_pts_us, strict=True)
    ]


def build_vl1_smoke_prompt(
    sampled_frame_ids: Sequence[int],
    sampled_pts_us: Sequence[int],
) -> str:
    """Build a prompt that enumerates every valid sampled_frame_id and its PTS."""
    manifest = build_vl1_frame_manifest(sampled_frame_ids, sampled_pts_us)
    frame_list = ", ".join(
        f"sampled_frame_id={item['sampled_frame_id']} (pts_us={item['pts_us']})"
        for item in manifest
    )
    valid_ids = [item["sampled_frame_id"] for item in manifest]
    return (
        f"You are inspecting {len(manifest)} ordered warehouse video frames: [{frame_list}]. "
        f"Every value in approximate_frame_indices MUST be one of the valid sampled_frame_id integers {valid_ids}. "
        "Respond ONLY with valid JSON matching this schema: "
        '{"summary": str, "observed_classes": [str], "temporal_order_verified": bool, '
        '"events": [{"event_type": "object_appeared"|"object_entered_zone"|"object_stationary"|"scene_activity_changed"|"other", '
        '"description": str, "approximate_frame_indices": [int]}]}.'
    )


def validate_vl1_smoke_output(
    raw_output: str | None,
    sampled_frame_ids: Sequence[int],
    *,
    parsed_output_override: dict[str, Any] | None = None,
) -> VL1SmokeValidationResult:
    """Validate JSON shape AND verify every approximate_frame_indices entry is in sampled_frame_ids.

    Preserves ``parsed_output`` whenever JSON/Pydantic parsing succeeds, even if
    frame references fail bounds validation.
    """
    try:
        if raw_output is not None:
            cleaned = strip_markdown_json_fence(raw_output)
            validated = VL1SmokeObservation.model_validate_json(cleaned)
        elif parsed_output_override is not None:
            validated = VL1SmokeObservation.model_validate(parsed_output_override)
        else:
            return VL1SmokeValidationResult(
                schema_valid=False,
                frame_references_valid=False,
                parsed_output=None,
                validation_error="Neither raw_output nor parsed_output_override was provided.",
            )
    except Exception as exc:
        return VL1SmokeValidationResult(
            schema_valid=False,
            frame_references_valid=False,
            parsed_output=None,
            validation_error=str(exc),
        )

    parsed = validated.model_dump()
    valid_ids = set(int(fid) for fid in sampled_frame_ids)
    out_of_range = sorted(
        {
            idx
            for event in validated.events
            for idx in event.approximate_frame_indices
            if idx not in valid_ids
        }
    )
    if out_of_range:
        return VL1SmokeValidationResult(
            schema_valid=False,
            frame_references_valid=False,
            parsed_output=parsed,
            out_of_range_frame_indices=out_of_range,
            validation_error=(
                f"Out-of-range approximate_frame_indices {out_of_range}; "
                f"valid sampled_frame_ids are {sorted(valid_ids)}."
            ),
        )

    return VL1SmokeValidationResult(
        schema_valid=True,
        frame_references_valid=True,
        parsed_output=parsed,
        out_of_range_frame_indices=[],
        validation_error=None,
    )
