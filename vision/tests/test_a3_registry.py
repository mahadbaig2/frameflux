"""Tests for A.3 fixture manifest, ML.2 taxonomy/splits, pilot queries, and tracker DAG."""
from pathlib import Path

from scripts.validate_warehouse_registry import validate_all


def test_warehouse_registry_and_splits_are_valid():
    summary = validate_all(Path("."))
    assert summary["fixtures_count"] == 4
    assert summary["queries_count"] == 10
    assert summary["tracker_records"] >= 84
