"""OP.3 detector release manifest, SHA-256 fail-closed, and rollback tests."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from vision.detection import (
    MissingArtifactError,
    MobileNetSSDAdapter,
    ModelSpecification,
    create_detector,
)
from vision.detection.warehouse import MODEL_HASH as LOCO_HASH


def test_detector_release_manifest_matches_pinned_artifacts():
    manifest = yaml.safe_load(Path("ml/registry/detector_release.yaml").read_text(encoding="utf-8"))
    assert manifest["release_id"] == "frameflux-detector-baseline-v1"

    champ = manifest["champion"]
    assert champ["model_id"] == "mobilenet-ssd"
    assert champ["version"] == f"caffe-{MobileNetSSDAdapter.CAFFEMODEL_SHA256[:12]}"
    assert champ["artifacts"]["config"]["sha256"] == MobileNetSSDAdapter.DEPLOY_PROTOTXT_SHA256
    assert champ["artifacts"]["weights"]["sha256"] == MobileNetSSDAdapter.CAFFEMODEL_SHA256
    assert champ["rollback_target"] == "mobilenet-ssd@caffe-52eed8be8052"

    quarantined = manifest["quarantined_benchmark_only"]
    assert quarantined["model_id"] == "warehouse-loco"
    assert quarantined["artifacts"]["weights"]["sha256"] == LOCO_HASH


def test_mobilenet_fail_closed_on_checksum_mismatch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    models_dir = tmp_path / ".models"
    models_dir.mkdir()
    (models_dir / "deploy.prototxt").write_text("corrupted-prototxt", encoding="utf-8")
    (models_dir / "mobilenet_iter_73000.caffemodel").write_bytes(b"corrupted-weights")
    monkeypatch.chdir(tmp_path)

    with pytest.raises(MissingArtifactError, match="checksum mismatch"):
        create_detector(ModelSpecification("mobilenet-ssd"))


def test_rollback_from_unavailable_candidate_to_champion():
    with pytest.raises(MissingArtifactError):
        create_detector(
            ModelSpecification(
                "roboflow:rfdetr-nano",
                extra={"endpoint": "http://127.0.0.1:1", "timeout_s": 0.5},
            )
        )
    if not Path(".models/mobilenet_iter_73000.caffemodel").is_file():
        pytest.skip("Baseline MobileNet SSD weights not provisioned")
    champion = create_detector(ModelSpecification("mobilenet-ssd"))
    try:
        assert champion.model_id == "mobilenet-ssd"
        assert champion.model_version == "caffe-52eed8be8052"
    finally:
        champion.close()
