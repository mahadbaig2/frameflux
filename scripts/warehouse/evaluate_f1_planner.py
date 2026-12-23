"""Exercise the F.1 query planner against the A.3 pilot query manifest for ML.9 / F.5 handoff."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from backend.app.search import (
    CameraDescriptor,
    PlanStatus,
    PrincipalContext,
    SearchRequest,
    ZoneDescriptor,
    plan_search_query,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
PILOT_QUERIES_PATH = REPO_ROOT / "tests" / "fixtures" / "warehouse" / "pilot_queries.json"
DEFAULT_OUTPUT_PATH = REPO_ROOT / "reports" / "F.1" / "pilot_planner_handoff.json"

# Fixed deterministic anchor clock for A.3 relative second offsets
ANCHOR_UTC = datetime(2026, 12, 21, 12, 0, 0, tzinfo=UTC)

PILOT_CAMERAS: list[CameraDescriptor] = [
    CameraDescriptor(
        camera_id="smartspaces-warehouse-026-cam0",
        name="Warehouse 026 camera 0",
        aliases=("Warehouse 026", "Warehouse 026 cam 0"),
    ),
    CameraDescriptor(
        camera_id="taltech-camera1",
        name="TalTech Camera 1",
        aliases=("simulated TalTech aisle", "TalTech aisle"),
    ),
    CameraDescriptor(
        camera_id="taltech-aisle-close-crop",
        name="TalTech Aisle Close Crop",
        aliases=("TalTech Close Crop",),
    ),
]

PILOT_ZONES: list[ZoneDescriptor] = [
    ZoneDescriptor(
        zone_id="zone-pickup-aisle",
        source_id="taltech-aisle-close-crop",
        name="Pickup aisle",
        kind="entry",
    ),
    ZoneDescriptor(
        zone_id="zone-exit-aisle",
        source_id="taltech-aisle-close-crop",
        name="Exit aisle",
        kind="exit",
    ),
]

# Expected planner annotations per A.3 pilot query ID (dev/val only; independent test split remains separate).
EXPECTED_PLANNER_ANNOTATIONS: dict[str, dict[str, Any]] = {
    "q01_object_forklift": {
        "expected_camera_ids": ["smartspaces-warehouse-026-cam0"],
        "expected_zone_ids": [],
        "expected_clarification": False,
        "expected_needs_temporal_verification": False,
    },
    "q02_appearance_attribute": {
        "expected_camera_ids": ["taltech-camera1"],
        "expected_zone_ids": [],
        "expected_clarification": False,
        "expected_needs_temporal_verification": False,
    },
    "q03_named_zone": {
        "expected_camera_ids": ["taltech-aisle-close-crop"],
        "expected_zone_ids": ["zone-pickup-aisle"],
        "expected_clarification": False,
        "expected_needs_temporal_verification": True,
    },
    "q04_stationary_object": {
        "expected_camera_ids": ["smartspaces-warehouse-026-cam0"],
        "expected_zone_ids": [],
        "expected_clarification": False,
        "expected_needs_temporal_verification": False,
    },
    "q05_time_filter": {
        "expected_camera_ids": ["smartspaces-warehouse-026-cam0"],
        "expected_zone_ids": [],
        "expected_clarification": False,
        "expected_needs_temporal_verification": False,
    },
    "q06_movement_transition": {
        "expected_camera_ids": ["taltech-aisle-close-crop"],
        "expected_zone_ids": ["zone-pickup-aisle", "zone-exit-aisle"],
        "expected_clarification": False,
        "expected_needs_temporal_verification": True,
    },
    "q07_confusable_relation": {
        "expected_camera_ids": ["smartspaces-warehouse-026-cam0"],
        "expected_zone_ids": [],
        "expected_clarification": False,
        "expected_needs_temporal_verification": True,
    },
    "q08_unsupported_negative": {
        "expected_camera_ids": ["smartspaces-warehouse-026-cam0"],
        "expected_zone_ids": [],
        "expected_clarification": False,
        "expected_needs_temporal_verification": True,
    },
    "q09_coverage_gap": {
        "expected_camera_ids": ["smartspaces-warehouse-026-cam0"],
        "expected_zone_ids": [],
        "expected_clarification": False,
        "expected_needs_temporal_verification": False,
    },
    "q10_sku_linked_movement": {
        "expected_camera_ids": ["taltech-aisle-close-crop"],
        "expected_zone_ids": [],
        "expected_clarification": False,
        "expected_needs_temporal_verification": False,
    },
}


def run_pilot_planner_handoff(
    pilot_path: Path = PILOT_QUERIES_PATH,
    output_path: Path | None = DEFAULT_OUTPUT_PATH,
) -> dict[str, Any]:
    """Run F.1 planner across all A.3 pilot queries and build the ML.9 / F.5 handoff report."""
    manifest = json.loads(pilot_path.read_text(encoding="utf-8"))
    principal = PrincipalContext(
        principal_id="local-dev-operator",
        authorized_camera_ids=tuple(c.camera_id for c in PILOT_CAMERAS),
    )

    rows: list[dict[str, Any]] = []
    splits_seen: dict[str, list[str]] = {}
    taxonomy_counts: dict[str, int] = {}
    matched_count = 0

    for item in manifest["queries"]:
        qid = item["id"]
        split = item["split"]
        category = item["category"]
        splits_seen.setdefault(split, []).append(qid)
        taxonomy_counts[category] = taxonomy_counts.get(category, 0) + 1

        t_start_s, t_end_s = item["time_scope_s"]
        start_at = ANCHOR_UTC + timedelta(seconds=float(t_start_s))
        end_at = ANCHOR_UTC + timedelta(seconds=float(t_end_s))

        # Let natural-language camera/zone resolution work where the query names them,
        # and pass explicit camera_ids when the A.3 manifest specifies fixture_id without naming it.
        expected = EXPECTED_PLANNER_ANNOTATIONS[qid]
        req = SearchRequest(
            query=item["text"],
            camera_ids=[item["fixture_id"]]
            if qid in {"q03_named_zone", "q06_movement_transition", "q07_confusable_relation", "q10_sku_linked_movement"}
            else None,
            start_at=start_at,
            end_at=end_at,
        )
        plan = plan_search_query(
            req,
            principal=principal,
            cameras=PILOT_CAMERAS,
            zones=PILOT_ZONES,
            now=ANCHOR_UTC + timedelta(minutes=10),
            facility_timezone="UTC",
        )

        observed_cameras = list(plan.authorized_camera_ids)
        observed_zones = list(plan.resolved_zone_ids)
        observed_clarification = plan.status == PlanStatus.NEEDS_CLARIFICATION
        observed_temporal = plan.needs_temporal_verification
        expected_window = [start_at.isoformat(), end_at.isoformat()]
        observed_window = (
            [plan.time_interval.start_utc.isoformat(), plan.time_interval.end_utc.isoformat()]
            if plan.time_interval is not None
            else None
        )

        all_match = (
            plan.executable
            and observed_cameras == expected["expected_camera_ids"]
            and observed_zones == expected["expected_zone_ids"]
            and observed_window == expected_window
            and observed_clarification == expected["expected_clarification"]
            and observed_temporal == expected["expected_needs_temporal_verification"]
        )
        if all_match:
            matched_count += 1

        rows.append(
            {
                "query_id": qid,
                "category": category,
                "split": split,
                "text": item["text"],
                "expected_abstention": item["expected_abstention"],
                "expected": {
                    **expected,
                    "expected_time_window_utc": expected_window,
                },
                "observed": {
                    "status": plan.status.value,
                    "executable": plan.executable,
                    "camera_ids": observed_cameras,
                    "zone_ids": observed_zones,
                    "time_window_utc": observed_window,
                    "clarification": observed_clarification,
                    "needs_temporal_verification": observed_temporal,
                    "temporal_verification_reasons": list(plan.temporal_verification_reasons),
                    "lexical_hints": list(plan.lexical_hints),
                    "event_type_hints": list(plan.event_type_hints),
                    "semantic_query": plan.semantic_query,
                },
                "all_planner_expectations_matched": all_match,
            }
        )

    report = {
        "schema_version": 1,
        "milestone": "F.1",
        "handoff_targets": ["ML.9", "F.2", "F.5"],
        "source_manifest": "tests/fixtures/warehouse/pilot_queries.json",
        "anchor_utc": ANCHOR_UTC.isoformat(),
        "split_isolation": {
            "dev_query_ids": splits_seen.get("dev", []),
            "val_query_ids": splits_seen.get("val", []),
            "independent_test_query_ids": [],
            "note": "Development and validation annotations are kept strictly distinct from the future independent test set.",
        },
        "query_taxonomy": taxonomy_counts,
        "summary": {
            "total_queries": len(rows),
            "planner_expectations_matched": matched_count,
        },
        "retrieval_metrics": {
            "status": "pending_f2_f5",
            "metrics": manifest["scoring_rule"]["metrics"],
            "note": "Retrieval metrics remain pending until real retrieval channels run in F.2-F.5.",
        },
        "queries": rows,
    }

    if output_path is not None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    return report


if __name__ == "__main__":
    result = run_pilot_planner_handoff()
    print(
        f"F.1 pilot planner handoff: {result['summary']['planner_expectations_matched']}/"
        f"{result['summary']['total_queries']} matched -> {DEFAULT_OUTPUT_PATH}"
    )
