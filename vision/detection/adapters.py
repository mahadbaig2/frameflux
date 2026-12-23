"""Typed detector adapter interface and model implementations."""
from __future__ import annotations

import hashlib
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from vision.processing import FrameInput, clip_and_filter_boxes, rgb_to_bgr

VOC_LABELS = (
    "background",
    "aeroplane",
    "bicycle",
    "bird",
    "boat",
    "bottle",
    "bus",
    "car",
    "cat",
    "chair",
    "cow",
    "diningtable",
    "dog",
    "horse",
    "motorbike",
    "person",
    "pottedplant",
    "sheep",
    "sofa",
    "train",
    "tvmonitor",
)


@dataclass(frozen=True, slots=True)
class ModelCapabilities:
    """Optional capability metadata exposed by a detector adapter."""

    supports_batch: bool = False
    provides_tracks: bool = False
    supported_devices: tuple[str, ...] = ("cpu",)
    supported_tasks: tuple[str, ...] = ("object-detection",)
    license_id: str = "unknown"


@dataclass(frozen=True, slots=True)
class ModelSpecification:
    """Configuration required to load a detector."""

    model_id: str
    device: str = "cpu"
    confidence_floor: float = 0.15
    weights_path: str | None = None
    config_path: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RawPredictions:
    """Standardized pixel-space detections returned by a DetectorAdapter."""

    xyxy_px: np.ndarray  # float32 (N, 4) in upright source pixels
    confidences: np.ndarray  # float32 (N,)
    class_ids: np.ndarray  # int64 (N,)
    labels: list[str]
    inference_ms: float
    model_id: str
    model_version: str
    device: str
    invalid_box_count: int = 0


class DetectorError(RuntimeError):
    """Base error for detector loading and execution."""


class MissingArtifactError(DetectorError):
    """Raised when required model weights or configs are missing."""


class InvalidOutputError(DetectorError):
    """Raised when a model returns malformed predictions."""


class DetectorAdapter(ABC):
    """Minimal typed interface for interchangeable object detectors."""

    capabilities: ModelCapabilities

    @property
    @abstractmethod
    def model_id(self) -> str:
        """Canonical model identifier."""

    @property
    @abstractmethod
    def model_version(self) -> str:
        """Resolved model revision or artifact digest."""

    @property
    @abstractmethod
    def device(self) -> str:
        """Resolved execution device (e.g. 'cpu', 'cuda:0')."""

    @abstractmethod
    def load(self, spec: ModelSpecification) -> None:
        """Load model weights and initialize runtime."""

    @abstractmethod
    def predict(self, frame: FrameInput) -> RawPredictions:
        """Run object detection on an upright RGB uint8 frame."""

    @abstractmethod
    def close(self) -> None:
        """Release model and runtime resources."""


def _file_sha256_short(path: Path) -> str:
    if not path.exists():
        return "missing"
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:12]


class MobileNetSSDAdapter(DetectorAdapter):
    """OpenCV DNN MobileNet SSD (Caffe, 20 VOC classes) CPU baseline."""

    DEPLOY_PROTOTXT_SHA256 = "2d180f723b3109e21f8287f6b3c691390d07b60eed998327cd3259ffa0e50608"
    CAFFEMODEL_SHA256 = "52eed8be80522c152a17fb56740de705b79881bde1a167e0e747310523685fc7"

    capabilities = ModelCapabilities(
        supports_batch=False,
        provides_tracks=False,
        supported_devices=("cpu",),
        supported_tasks=("object-detection",),
        license_id="MIT (chuanqi305/MobileNet-SSD)",
    )

    def __init__(self) -> None:
        self._net: cv2.dnn.Net | None = None
        self._spec: ModelSpecification | None = None
        self._version: str = "unloaded"

    @property
    def model_id(self) -> str:
        return "mobilenet-ssd"

    @property
    def model_version(self) -> str:
        return self._version

    @property
    def device(self) -> str:
        return "cpu"

    def load(self, spec: ModelSpecification) -> None:
        prototxt = Path(spec.config_path or ".models/deploy.prototxt")
        caffemodel = Path(spec.weights_path or ".models/mobilenet_iter_73000.caffemodel")
        if not prototxt.exists() or not caffemodel.exists():
            raise MissingArtifactError(
                f"MobileNet SSD artifacts missing: {prototxt} / {caffemodel}. Run fetch_assets.py."
            )
        if spec.config_path is None:
            with prototxt.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != self.DEPLOY_PROTOTXT_SHA256:
                    raise MissingArtifactError(f"MobileNet SSD config checksum mismatch: {prototxt}")
        if spec.weights_path is None:
            with caffemodel.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != self.CAFFEMODEL_SHA256:
                    raise MissingArtifactError(f"MobileNet SSD weights checksum mismatch: {caffemodel}")
        cv2.setNumThreads(int(spec.extra.get("num_threads", 2)))
        self._net = cv2.dnn.readNetFromCaffe(str(prototxt), str(caffemodel))
        self._spec = spec
        self._version = f"caffe-{_file_sha256_short(caffemodel)}"

    def predict(self, frame: FrameInput) -> RawPredictions:
        if self._net is None or self._spec is None:
            raise DetectorError("MobileNetSSDAdapter is not loaded")

        t0 = time.perf_counter()
        bgr = rgb_to_bgr(frame.rgb)
        blob = cv2.dnn.blobFromImage(bgr, 1.0 / 127.5, (300, 300), (127.5, 127.5, 127.5))
        self._net.setInput(blob)
        out = self._net.forward()
        inference_ms = (time.perf_counter() - t0) * 1000.0

        rows = out[0, 0]
        floor = self._spec.confidence_floor
        rows = rows[rows[:, 2] >= floor]
        if len(rows) == 0:
            return RawPredictions(
                xyxy_px=np.empty((0, 4), dtype=np.float32),
                confidences=np.empty((0,), dtype=np.float32),
                class_ids=np.empty((0,), dtype=np.int64),
                labels=[],
                inference_ms=inference_ms,
                model_id=self.model_id,
                model_version=self.model_version,
                device=self.device,
                invalid_box_count=0,
            )

        raw_boxes = rows[:, 3:7].astype(np.float32)
        raw_boxes[:, [0, 2]] *= float(frame.width)
        raw_boxes[:, [1, 3]] *= float(frame.height)
        scores = rows[:, 2].astype(np.float32)
        cids = rows[:, 1].astype(np.int64)

        boxes, scores, cids, invalid_count = clip_and_filter_boxes(
            raw_boxes, scores, cids, frame.width, frame.height
        )
        labels = [VOC_LABELS[c] if 0 <= c < len(VOC_LABELS) else f"class_{c}" for c in cids]
        return RawPredictions(
            xyxy_px=boxes,
            confidences=scores,
            class_ids=cids,
            labels=labels,
            inference_ms=inference_ms,
            model_id=self.model_id,
            model_version=self.model_version,
            device=self.device,
            invalid_box_count=invalid_count,
        )

    def close(self) -> None:
        self._net = None
        self._spec = None


class RFDETRNanoAdapter(DetectorAdapter):
    """Native RF-DETR Nano (Apache-2.0) detector adapter."""

    capabilities = ModelCapabilities(
        supports_batch=False,
        provides_tracks=False,
        supported_devices=("cpu", "cuda"),
        supported_tasks=("object-detection",),
        license_id="Apache-2.0 (roboflow/rf-detr)",
    )

    def __init__(self) -> None:
        self._model: Any = None
        self._spec: ModelSpecification | None = None
        self._device: str = "cpu"
        self._version: str = "unloaded"
        self._class_names: dict[int, str] = {}

    @property
    def model_id(self) -> str:
        return "rfdetr-nano"

    @property
    def model_version(self) -> str:
        return self._version

    @property
    def device(self) -> str:
        return self._device

    def load(self, spec: ModelSpecification) -> None:
        try:
            import torch
            from rfdetr import RFDETRNano
        except (ImportError, OSError) as exc:
            raise MissingArtifactError(
                f"rfdetr/torch runtime unavailable on this host: {exc}"
            ) from exc

        requested = spec.device.lower()
        if requested.startswith("cuda") and not torch.cuda.is_available():
            resolved_device = "cpu"
        else:
            resolved_device = requested

        self._device = resolved_device
        kwargs: dict[str, Any] = {"device": resolved_device}
        if spec.weights_path:
            kwargs["pretrain_weights"] = spec.weights_path
        self._model = RFDETRNano(**kwargs)
        self._spec = spec
        names = getattr(self._model, "class_names", {}) or {}
        self._class_names = names if isinstance(names, dict) else dict(enumerate(names))
        try:
            import importlib.metadata as meta

            ver = meta.version("rfdetr")
        except meta.PackageNotFoundError:
            ver = "unknown"
        self._version = f"rfdetr-{ver}"

        # Warmup once on a tiny blank frame if requested
        if spec.extra.get("warmup", False):
            dummy = np.zeros((384, 384, 3), dtype=np.uint8)
            self._model.predict(dummy, threshold=spec.confidence_floor)

    def predict(self, frame: FrameInput) -> RawPredictions:
        if self._model is None or self._spec is None:
            raise DetectorError("RFDETRNanoAdapter is not loaded")

        t0 = time.perf_counter()
        # RF-DETR accepts RGB uint8 ndarray directly and handles its own 384x384 preprocessing
        # and coordinate scaling back to input image dimensions.
        detections = self._model.predict(frame.rgb, threshold=self._spec.confidence_floor)
        inference_ms = (time.perf_counter() - t0) * 1000.0

        if detections is None or len(detections) == 0:
            return RawPredictions(
                xyxy_px=np.empty((0, 4), dtype=np.float32),
                confidences=np.empty((0,), dtype=np.float32),
                class_ids=np.empty((0,), dtype=np.int64),
                labels=[],
                inference_ms=inference_ms,
                model_id=self.model_id,
                model_version=self.model_version,
                device=self.device,
                invalid_box_count=0,
            )

        raw_boxes = np.asarray(detections.xyxy, dtype=np.float32)
        scores = (
            np.asarray(detections.confidence, dtype=np.float32)
            if detections.confidence is not None
            else np.ones((len(raw_boxes),), dtype=np.float32)
        )
        cids = (
            np.asarray(detections.class_id, dtype=np.int64)
            if detections.class_id is not None
            else np.zeros((len(raw_boxes),), dtype=np.int64)
        )

        boxes, scores, cids, invalid_count = clip_and_filter_boxes(
            raw_boxes, scores, cids, frame.width, frame.height
        )
        # Pretrained COCO uses sparse category IDs. Prefer SDK-resolved names.
        names = getattr(detections, "data", {}).get("class_name")
        resolved = dict(zip(detections.class_id, names, strict=True)) if names is not None else self._class_names
        labels = [str(resolved.get(int(c), f"class_{int(c)}")) for c in cids]
        return RawPredictions(
            xyxy_px=boxes,
            confidences=scores,
            class_ids=cids,
            labels=labels,
            inference_ms=inference_ms,
            model_id=self.model_id,
            model_version=self.model_version,
            device=self.device,
            invalid_box_count=invalid_count,
        )

    def close(self) -> None:
        self._model = None
        self._spec = None


def create_detector(spec: ModelSpecification) -> DetectorAdapter:
    """Factory for supported detector adapters."""
    key = spec.model_id.lower()
    adapter: DetectorAdapter
    if spec.extra.get("backend") == "roboflow" or key == "roboflow" or key.startswith("roboflow:"):
        from .roboflow import RoboflowInferenceAdapter

        adapter = RoboflowInferenceAdapter()
    elif key in ("mobilenet-ssd", "mobilenet_ssd"):
        adapter = MobileNetSSDAdapter()
    elif key in ("rfdetr-nano", "rfdetr_nano"):
        adapter = RFDETRNanoAdapter()
    elif key == "warehouse-loco":
        from .warehouse import WarehouseDetector

        adapter = WarehouseDetector()
    else:
        raise ValueError(f"Unsupported model_id: {spec.model_id!r}")
    adapter.load(spec)
    return adapter
