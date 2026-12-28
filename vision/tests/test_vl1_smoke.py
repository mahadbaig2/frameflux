"""Focused tests for VL.1.2 Qwen3-VL smoke output and frame-reference validation."""
from __future__ import annotations

import json

from vision.contracts import (
    build_vl1_frame_manifest,
    build_vl1_smoke_prompt,
    validate_vl1_smoke_output,
)


def _sample_payload(indices_list: list[list[int]]) -> str:
    return json.dumps(
        {
            "summary": "Forklift moving across warehouse aisle.",
            "observed_classes": ["forklift", "pallet", "person"],
            "temporal_order_verified": True,
            "events": [
                {
                    "event_type": "object_appeared",
                    "description": f"Event {i}",
                    "approximate_frame_indices": idxs,
                }
                for i, idxs in enumerate(indices_list)
            ],
        }
    )


def test_vl1_smoke_accepts_valid_sampled_frame_ids() -> None:
    sampled_ids = [0, 1, 2, 3, 4, 5]
    raw = f"```json\n{_sample_payload([[0], [2, 3], [5]])}\n```"
    result = validate_vl1_smoke_output(raw, sampled_ids)

    assert result.schema_valid is True
    assert result.frame_references_valid is True
    assert result.out_of_range_frame_indices == []
    assert result.validation_error is None
    assert result.parsed_output is not None
    assert len(result.parsed_output["events"]) == 3


def test_vl1_smoke_rejects_out_of_range_frame_ids_and_preserves_parsed_output() -> None:
    sampled_ids = [0, 1, 2, 3, 4, 5]
    raw = _sample_payload([[3], [4], [5], [6], [7], [8]])
    result = validate_vl1_smoke_output(raw, sampled_ids)

    assert result.schema_valid is False
    assert result.frame_references_valid is False
    assert result.out_of_range_frame_indices == [6, 7, 8]
    assert result.validation_error is not None
    assert "6, 7, 8" in result.validation_error
    assert result.parsed_output is not None
    assert len(result.parsed_output["events"]) == 6


def test_vl1_smoke_rejects_negative_frame_ids() -> None:
    sampled_ids = [0, 1, 2, 3, 4, 5]
    raw = _sample_payload([[-1], [0]])
    result = validate_vl1_smoke_output(raw, sampled_ids)

    assert result.schema_valid is False
    assert result.frame_references_valid is False
    assert result.out_of_range_frame_indices == [-1]
    assert result.parsed_output is not None


def test_vl1_smoke_rejects_truncated_json() -> None:
    result = validate_vl1_smoke_output('```json\n{"summary": "trunc', [0, 1, 2, 3, 4, 5])

    assert result.schema_valid is False
    assert result.frame_references_valid is False
    assert result.parsed_output is None
    assert result.validation_error is not None


def test_vl1_prompt_and_manifest_include_explicit_sampled_frame_ids() -> None:
    sampled_ids = [0, 1, 2, 3, 4, 5]
    pts_us = [0, 2375000, 4750000, 7166666, 9541666, 11958333]
    manifest = build_vl1_frame_manifest(sampled_ids, pts_us)
    prompt = build_vl1_smoke_prompt(sampled_ids, pts_us)

    assert manifest[0] == {"sampled_frame_id": 0, "pts_us": 0}
    assert manifest[-1] == {"sampled_frame_id": 5, "pts_us": 11958333}
    assert "sampled_frame_id=0 (pts_us=0)" in prompt
    assert "sampled_frame_id=5 (pts_us=11958333)" in prompt
    assert "[0, 1, 2, 3, 4, 5]" in prompt
