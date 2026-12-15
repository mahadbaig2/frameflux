"""Opt-in warehouse detector for the pinned FreightLens LOCO ONNX export."""
from __future__ import annotations

import hashlib
import time
from pathlib import Path

import cv2
import numpy as np

from vision.processing import FrameInput, clip_and_filter_boxes, letterbox_frame, unletterbox_boxes

from .adapters import (
    DetectorAdapter,
    InvalidOutputError,
    MissingArtifactError,
    ModelCapabilities,
    ModelSpecification,
    RawPredictions,
)

LABELS = ("small_load_carrier", "forklift", "pallet", "stillage", "pallet_truck")
MODEL_PATH = Path(".models/warehouse/loco.onnx")
MODEL_HASH = "3760e6c7dac8016e6bbf3038487281282380d72f22660fc58a5b42329d4370f8"


class WarehouseDetector(DetectorAdapter):
    capabilities = ModelCapabilities(
        supports_batch=False, provides_tracks=False, supported_devices=("cpu",),
        supported_tasks=("object-detection",), license_id="AGPL-3.0",
    )

    model_id = "warehouse-loco"
    device = "cpu"
    model_version = f"loco-{MODEL_HASH[:12]}"

    def __init__(self):
        self._session = None
        self._floor = 0.2

    def load(self, spec: ModelSpecification) -> None:
        try:
            import onnxruntime as ort
        except ImportError as exc:
            raise MissingArtifactError("Install requirements-warehouse.txt for the warehouse detector") from exc
        path = Path(spec.weights_path) if spec.weights_path else MODEL_PATH
        if not path.is_file():
            raise MissingArtifactError("Run python -m benchmarks.warehouse_assets to provision the detector")
        with path.open("rb") as artifact:
            if hashlib.file_digest(artifact, "sha256").hexdigest() != MODEL_HASH:
                raise MissingArtifactError("Warehouse detector checksum mismatch")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self._session = ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])
        self._floor = spec.confidence_floor

    def predict(self, frame: FrameInput) -> RawPredictions:
        if self._session is None:
            raise MissingArtifactError("Warehouse detector is not loaded")
        start = time.perf_counter()
        image, transform = letterbox_frame(frame.rgb, 640, 640)
        tensor = np.ascontiguousarray(image.transpose(2, 0, 1)[None], dtype=np.float32) / 255
        raw, = self._session.run(None, {"images": tensor})
        if raw.shape != (1, 4 + len(LABELS), 8400):
            raise InvalidOutputError(f"Unexpected warehouse detection shape {raw.shape}")
        rows = raw[0].T
        classes = rows[:, 4:].argmax(axis=1)
        scores = rows[np.arange(len(rows)), 4 + classes]
        mask = np.isfinite(rows).all(axis=1) & (scores >= self._floor) & (rows[:, 2:4] > 0).all(axis=1)
        centers, scores, classes = rows[mask, :4], scores[mask], classes[mask]
        xywh = centers.copy()
        xywh[:, :2] -= xywh[:, 2:] / 2
        keep: list[int] = []
        for label in np.unique(classes):
            idx = np.flatnonzero(classes == label)
            selected = cv2.dnn.NMSBoxes(xywh[idx].tolist(), scores[idx].tolist(), self._floor, 0.45)
            keep.extend(idx[np.asarray(selected, dtype=int).reshape(-1)].tolist())
        boxes = xywh[keep].copy()
        boxes[:, 2:] += boxes[:, :2]
        boxes, scores, classes, invalid = clip_and_filter_boxes(
            unletterbox_boxes(boxes, transform), scores[keep], classes[keep], frame.width, frame.height
        )
        return RawPredictions(
            xyxy_px=boxes, confidences=scores, class_ids=classes, labels=[LABELS[i] for i in classes],
            inference_ms=(time.perf_counter()-start)*1000, model_id=self.model_id,
            model_version=self.model_version, device=self.device, invalid_box_count=invalid,
        )

    def close(self) -> None:
        self._session = None
