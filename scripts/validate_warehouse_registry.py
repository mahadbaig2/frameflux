"""Validate FrameFlux A.3/ML.1/ML.2 manifests, taxonomy, splits, pilot queries, and tracker."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml


def validate_all(root: Path = Path(".")) -> dict:
    sources = yaml.safe_load((root / "ml/datasets/manifests/sources.yaml").read_text(encoding="utf-8"))
    taxonomy = yaml.safe_load((root / "ml/configs/taxonomy.yaml").read_text(encoding="utf-8"))
    manifest = json.loads((root / "tests/fixtures/warehouse/manifest.json").read_text(encoding="utf-8"))
    splits = json.loads((root / "ml/datasets/manifests/splits.json").read_text(encoding="utf-8"))
    queries = json.loads((root / "tests/fixtures/warehouse/pilot_queries.json").read_text(encoding="utf-8"))
    tracker = yaml.safe_load((root / "docs/warehouse/tracker.yaml").read_text(encoding="utf-8"))

    # 1. Taxonomy validation
    canonical = {c["name"] for c in taxonomy["canonical_classes"]}
    allowed_targets = canonical | {"unknown", "ignore"}
    assert taxonomy["special_policies"]["preserve_original_labels"] is True
    for src_name, mapping in taxonomy["source_mappings"].items():
        for raw_label, target in mapping.items():
            assert target in allowed_targets, f"Invalid taxonomy mapping {src_name}.{raw_label} -> {target}"

    # 2. Fixture manifest + duplicate + ancestor grouping validation
    fixtures = manifest["fixtures"]
    fixture_by_id = {f["id"]: f for f in fixtures}
    assert len(fixture_by_id) == len(fixtures), "Duplicate fixture IDs"
    sha_seen: dict[str, str] = {}
    for f in fixtures:
        sha = f["sha256"]
        assert sha not in sha_seen, f"Duplicate SHA256 {sha}: {sha_seen[sha]} and {f['id']}"
        sha_seen[sha] = f["id"]
        if f["parent_id"] is not None:
            parent = fixture_by_id[f["parent_id"]]
            assert f["recording_group"] == parent["recording_group"], f"Group mismatch for {f['id']}"
            assert f["split"] == parent["split"], f"Split leakage between {f['id']} and {f['parent_id']}"

    # 3. Splits validation (zero group overlap, exact fixture match)
    seen_groups: dict[str, str] = {}
    seen_fixtures: dict[str, str] = {}
    for split_name, info in splits["splits"].items():
        assert len(info["fixture_ids"]) == info["fixture_count"], f"Count mismatch in {split_name}"
        for g in info["recording_groups"]:
            assert g not in seen_groups, f"Group {g} in both {seen_groups[g]} and {split_name}"
            seen_groups[g] = split_name
        for fid in info["fixture_ids"]:
            assert fid in fixture_by_id, f"Unknown fixture {fid} in split {split_name}"
            assert fid not in seen_fixtures, f"Fixture {fid} in multiple splits"
            seen_fixtures[fid] = split_name
            assert fixture_by_id[fid]["split"] == split_name
    assert set(seen_fixtures) == set(fixture_by_id), "Unassigned fixtures in manifest"

    # 4. Pilot queries validation
    q_list = queries["queries"]
    assert len(q_list) == 10, f"Expected 10 pilot queries, got {len(q_list)}"
    q_ids = {q["id"] for q in q_list}
    assert len(q_ids) == 10, "Duplicate query IDs"
    for q in q_list:
        f = fixture_by_id[q["fixture_id"]]
        assert q["split"] == f["split"], f"Query {q['id']} split mismatch"
        t0, t1 = q["time_scope_s"]
        assert 0.0 <= t0 < t1
        if q["expected_clip_bounds_s"] is not None:
            c0, c1 = q["expected_clip_bounds_s"]
            assert 0.0 <= c0 < c1 <= f["duration_s"] + 1e-6, f"Clip bounds out of range in {q['id']}"
        assert q["evidence_pointers"], f"Missing evidence pointers in {q['id']}"

    # 5. Tracker DAG validation
    records = tracker["records"]
    ids = [r["id"] for r in records]
    assert len(ids) == len(set(ids)), "Duplicate tracker IDs"
    id_set = set(ids)
    adj = {i: [] for i in ids}
    for r in records:
        for field in ("depends_on", "optional_depends_on"):
            for d in (r.get(field) or []):
                assert d in id_set, f"Missing dependency {d} in {r['id']}"
                adj[r["id"]].append(d)
    color = {i: 0 for i in ids}

    def dfs(u: str) -> None:
        color[u] = 1
        for v in adj[u]:
            assert color[v] != 1, f"Cycle detected: {u} -> {v}"
            if color[v] == 0:
                dfs(v)
        color[u] = 2

    for i in ids:
        if color[i] == 0:
            dfs(i)

    splits_sha = hashlib.sha256((root / "ml/datasets/manifests/splits.json").read_bytes()).hexdigest()
    queries_sha = hashlib.sha256((root / "tests/fixtures/warehouse/pilot_queries.json").read_bytes()).hexdigest()
    return {
        "sources_count": len(sources["referenced_repo_assets"]),
        "fixtures_count": len(fixtures),
        "queries_count": len(q_list),
        "tracker_records": len(records),
        "splits_sha256": splits_sha,
        "pilot_queries_sha256": queries_sha,
    }


if __name__ == "__main__":
    print(json.dumps(validate_all(), indent=2))
