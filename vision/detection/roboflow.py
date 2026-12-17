"""Opt-in detector adapter for the isolated local Roboflow Inference service."""
from __future__ import annotations

import base64
import ipaddress
import math
import os
import re
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import cv2
import numpy as np
import requests
import yaml

from vision.processing import FrameInput, clip_and_filter_boxes, rgb_to_bgr

from .adapters import (
    DetectorAdapter,
    DetectorError,
    InvalidOutputError,
    MissingArtifactError,
    ModelCapabilities,
    ModelSpecification,
    RawPredictions,
)

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
TRUSTED_MODEL_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]*(/[a-zA-Z0-9_.-]+)?$")
DEFAULT_TAXONOMY_PATH = Path("ml/configs/taxonomy.yaml")
UNKNOWN_CLASS_ID = 10
UNKNOWN_CLASS_LABEL = "unknown"
DEFAULT_CANONICAL_CLASSES: dict[str, int] = {
    "forklift": 0,
    "pallet": 1,
    "pallet_truck": 2,
    "box": 3,
    "container": 4,
    "stillage": 5,
    "person": 6,
    "truck": 7,
    "van": 8,
    "trolley": 9,
}


def validate_local_endpoint(endpoint: str) -> str:
    """Validate an explicit loopback HTTP URL with no embedded credentials."""
    parsed = urlparse(endpoint.strip())
    if parsed.scheme != "http":
        raise DetectorError(f"Roboflow endpoint must use http:// loopback, got {parsed.scheme!r}")
    if parsed.username or parsed.password:
        raise DetectorError("Roboflow endpoint URL must not contain embedded credentials")
    host = (parsed.hostname or "").lower()
    if host not in LOOPBACK_HOSTS:
        try:
            addr = ipaddress.ip_address(host)
            if not addr.is_loopback:
                raise DetectorError(f"Non-loopback Roboflow endpoint rejected: {host!r}")
        except ValueError as exc:
            raise DetectorError(f"Untrusted Roboflow endpoint rejected: {host!r}") from exc
    if parsed.port is None:
        raise DetectorError("Roboflow endpoint must include an explicit port (e.g. http://127.0.0.1:9001)")
    return f"{parsed.scheme}://{parsed.netloc}"


def validate_model_id(model_id: str) -> str:
    """Validate a trusted Roboflow model ID (stripping optional 'roboflow:' prefix)."""
    cleaned = model_id.strip()
    if cleaned.lower().startswith("roboflow:"):
        cleaned = cleaned.split(":", 1)[1].strip()
    if not cleaned or not TRUSTED_MODEL_ID_RE.match(cleaned):
        raise DetectorError(f"Invalid or untrusted Roboflow model_id: {model_id!r}")
    return cleaned


def load_canonical_taxonomy(path: Path | None = None) -> dict[str, int]:
    """Load canonical class name -> ID mapping from taxonomy.yaml."""
    target = path or DEFAULT_TAXONOMY_PATH
    if not target.is_file():
        return dict(DEFAULT_CANONICAL_CLASSES)
    raw = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    entries = raw.get("canonical_classes") or []
    mapping: dict[str, int] = {}
    for item in entries:
        if isinstance(item, dict) and "name" in item and "id" in item:
            mapping[str(item["name"]).strip().lower()] = int(item["id"])
    return mapping or dict(DEFAULT_CANONICAL_CLASSES)


def _sanitize_error(message: str, secrets: tuple[str, ...]) -> str:
    cleaned = message
    for secret in secrets:
        if secret:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    return cleaned


class RoboflowInferenceAdapter(DetectorAdapter):
    """Loopback HTTP adapter for the isolated self-hosted Roboflow Inference service."""

    capabilities = ModelCapabilities(
        supports_batch=False,
        provides_tracks=False,
        supported_devices=("cpu",),
        supported_tasks=("object-detection",),
        license_id="Apache-2.0 (roboflow/inference + rfdetr-nano)",
    )

    def __init__(self) -> None:
        self._session: requests.Session | None = None
        self._spec: ModelSpecification | None = None
        self._endpoint: str = ""
        self._roboflow_model_id: str = "rfdetr-nano"
        self._model_version: str = "unloaded"
        self._timeout_s: float = 10.0
        self._inflight_guard = threading.BoundedSemaphore(1)
        self._taxonomy: dict[str, int] = dict(DEFAULT_CANONICAL_CLASSES)
        self._secrets: tuple[str, ...] = ()
        self._last_server_ms: float | None = None

    @property
    def model_id(self) -> str:
        return f"roboflow:{self._roboflow_model_id}"

    @property
    def model_version(self) -> str:
        return self._model_version

    @property
    def device(self) -> str:
        return "cpu"

    @property
    def last_server_ms(self) -> float | None:
        """Server-reported inference time in milliseconds from the latest call."""
        return self._last_server_ms

    def load(self, spec: ModelSpecification) -> None:
        endpoint_raw = str(spec.extra.get("endpoint") or os.getenv("FRAMEFLUX_ROBOFLOW_ENDPOINT", "http://127.0.0.1:9001"))
        self._endpoint = validate_local_endpoint(endpoint_raw)

        model_raw = str(spec.extra.get("roboflow_model_id") or spec.model_id)
        if model_raw.strip().lower() == "roboflow":
            model_raw = os.getenv("FRAMEFLUX_ROBOFLOW_MODEL_ID", "rfdetr-nano")
        self._roboflow_model_id = validate_model_id(model_raw)

        timeout_s = float(spec.extra.get("timeout_s") or os.getenv("FRAMEFLUX_ROBOFLOW_TIMEOUT_S", "10.0"))
        if not math.isfinite(timeout_s) or timeout_s <= 0:
            raise DetectorError(f"Roboflow timeout_s must be finite and > 0, got {timeout_s!r}")
        self._timeout_s = timeout_s

        max_inflight = int(spec.extra.get("max_inflight", 1))
        if max_inflight < 1:
            raise DetectorError(f"Roboflow max_inflight must be >= 1, got {max_inflight}")
        self._inflight_guard = threading.BoundedSemaphore(max_inflight)

        tax_path = Path(spec.extra["taxonomy_path"]) if spec.extra.get("taxonomy_path") else None
        self._taxonomy = load_canonical_taxonomy(tax_path)

        api_key_env = str(spec.extra.get("api_key_env") or os.getenv("FRAMEFLUX_ROBOFLOW_API_KEY_ENV", "ROBOFLOW_API_KEY"))
        api_key = os.environ.get(api_key_env, "").strip()
        self._secrets = (api_key,) if api_key else ()

        session = requests.Session()
        if api_key:
            session.headers["Authorization"] = f"Bearer {api_key}"

        try:
            resp = session.get(f"{self._endpoint}/info", timeout=min(self._timeout_s, 10.0), allow_redirects=False)
            if 300 <= resp.status_code < 400:
                raise MissingArtifactError(f"Roboflow /info redirect rejected (HTTP {resp.status_code})")
            resp.raise_for_status()
            info = resp.json()
            if not isinstance(info, dict) or "version" not in info:
                raise InvalidOutputError(f"Unexpected Roboflow /info payload: {info!r}")
        except (MissingArtifactError, InvalidOutputError):
            session.close()
            raise
        except (requests.exceptions.JSONDecodeError, ValueError) as exc:
            session.close()
            raise InvalidOutputError(f"Invalid JSON from Roboflow /info: {exc}") from exc
        except requests.RequestException as exc:
            session.close()
            raise MissingArtifactError(
                f"Roboflow Inference service unavailable at {self._endpoint}: "
                f"{_sanitize_error(str(exc), self._secrets)}"
            ) from exc

        self._session = session
        self._spec = spec
        self._model_version = f"roboflow-{info['version']}:{self._roboflow_model_id}"

        if spec.extra.get("warmup", False):
            dummy = np.zeros((384, 384, 3), dtype=np.uint8)
            from uuid import uuid4

            self.predict(FrameInput(dummy, 384, 384, 0, 0, uuid4(), uuid4()))

    def _map_label(self, raw_label: str) -> tuple[int, str]:
        normalized = raw_label.strip().lower().replace(" ", "_")
        if normalized in self._taxonomy:
            return self._taxonomy[normalized], normalized
        return UNKNOWN_CLASS_ID, UNKNOWN_CLASS_LABEL

    def _decode_response(self, payload: Any, frame: FrameInput, adapter_ms: float) -> RawPredictions:
        if not isinstance(payload, dict):
            raise InvalidOutputError(f"Expected dict from Roboflow inference, got {type(payload).__name__}")
        if "predictions" not in payload or not isinstance(payload["predictions"], list):
            raise InvalidOutputError("Roboflow response missing required 'predictions' list")
        image_meta = payload.get("image")
        if not isinstance(image_meta, dict) or "width" not in image_meta or "height" not in image_meta:
            raise InvalidOutputError("Roboflow response missing 'image.width' / 'image.height'")

        try:
            resp_w = float(image_meta["width"])
            resp_h = float(image_meta["height"])
        except (TypeError, ValueError) as exc:
            raise InvalidOutputError(f"Invalid 'image' dimensions in Roboflow response: {image_meta!r}") from exc
        if not math.isfinite(resp_w) or not math.isfinite(resp_h) or resp_w <= 0 or resp_h <= 0:
            raise InvalidOutputError(f"Non-positive 'image' dimensions in Roboflow response: {resp_w}x{resp_h}")

        server_time = payload.get("time")
        self._last_server_ms = float(server_time) * 1000.0 if isinstance(server_time, (int, float)) else None

        resolved_meta = payload.get("resolved_model")
        if isinstance(resolved_meta, dict) and resolved_meta.get("model_id"):
            pkg = str(resolved_meta.get("model_package_id") or "")[:12]
            base_ver = self._model_version.split(":", 1)[0]
            self._model_version = f"{base_ver}:{resolved_meta['model_id']}" + (f":{pkg}" if pkg else "")

        preds = payload["predictions"]
        if not preds:
            return RawPredictions(
                xyxy_px=np.empty((0, 4), dtype=np.float32),
                confidences=np.empty((0,), dtype=np.float32),
                class_ids=np.empty((0,), dtype=np.int64),
                labels=[],
                inference_ms=adapter_ms,
                model_id=self.model_id,
                model_version=self.model_version,
                device=self.device,
                invalid_box_count=0,
            )

        scale_x = float(frame.width) / resp_w
        scale_y = float(frame.height) / resp_h
        raw_boxes: list[list[float]] = []
        raw_scores: list[float] = []
        raw_cids: list[int] = []
        raw_labels: list[str] = []
        invalid_count = 0

        for idx, pred in enumerate(preds):
            if not isinstance(pred, dict):
                raise InvalidOutputError(f"Prediction[{idx}] must be an object, got {type(pred).__name__}")
            for req_key in ("x", "y", "width", "height", "confidence", "class"):
                if req_key not in pred:
                    raise InvalidOutputError(f"Prediction[{idx}] missing required field {req_key!r}")
            try:
                cx = float(pred["x"])
                cy = float(pred["y"])
                bw = float(pred["width"])
                bh = float(pred["height"])
                conf = float(pred["confidence"])
            except (TypeError, ValueError) as exc:
                raise InvalidOutputError(f"Prediction[{idx}] has non-numeric box/score") from exc

            if not all(math.isfinite(v) for v in (cx, cy, bw, bh, conf)):
                raise InvalidOutputError(f"Prediction[{idx}] contains non-finite values")
            if conf < 0.0 or conf > 1.0:
                raise InvalidOutputError(f"Prediction[{idx}].confidence out of [0, 1]: {conf}")
            if bw <= 0.0 or bh <= 0.0:
                invalid_count += 1
                continue

            x1 = (cx - bw / 2.0) * scale_x
            y1 = (cy - bh / 2.0) * scale_y
            x2 = (cx + bw / 2.0) * scale_x
            y2 = (cy + bh / 2.0) * scale_y
            cid, label = self._map_label(str(pred["class"]))
            raw_boxes.append([x1, y1, x2, y2])
            raw_scores.append(conf)
            raw_cids.append(cid)
            raw_labels.append(label)

        if not raw_boxes:
            return RawPredictions(
                xyxy_px=np.empty((0, 4), dtype=np.float32),
                confidences=np.empty((0,), dtype=np.float32),
                class_ids=np.empty((0,), dtype=np.int64),
                labels=[],
                inference_ms=adapter_ms,
                model_id=self.model_id,
                model_version=self.model_version,
                device=self.device,
                invalid_box_count=invalid_count,
            )

        boxes_arr = np.asarray(raw_boxes, dtype=np.float32)
        scores_arr = np.asarray(raw_scores, dtype=np.float32)
        cids_arr = np.asarray(raw_cids, dtype=np.int64)
        valid_mask_before = len(boxes_arr)
        boxes, scores, cids, clipped_invalid = clip_and_filter_boxes(
            boxes_arr, scores_arr, cids_arr, frame.width, frame.height
        )
        # Re-align labels with surviving indices when clip_and_filter_boxes drops degenerate boxes.
        if len(boxes) == valid_mask_before:
            labels = raw_labels
        else:
            x1 = np.clip(boxes_arr[:, 0], 0.0, float(frame.width))
            y1 = np.clip(boxes_arr[:, 1], 0.0, float(frame.height))
            x2 = np.clip(boxes_arr[:, 2], 0.0, float(frame.width))
            y2 = np.clip(boxes_arr[:, 3], 0.0, float(frame.height))
            keep = (x2 > x1) & (y2 > y1) & np.isfinite(scores_arr)
            labels = [lbl for lbl, ok in zip(raw_labels, keep.tolist(), strict=True) if ok]

        return RawPredictions(
            xyxy_px=boxes,
            confidences=scores,
            class_ids=cids,
            labels=labels,
            inference_ms=adapter_ms,
            model_id=self.model_id,
            model_version=self.model_version,
            device=self.device,
            invalid_box_count=invalid_count + clipped_invalid,
        )

    def predict(self, frame: FrameInput) -> RawPredictions:
        if self._session is None or self._spec is None:
            raise DetectorError("RoboflowInferenceAdapter is not loaded")

        t0 = time.perf_counter()
        bgr = rgb_to_bgr(frame.rgb)
        ok, encoded = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
        if not ok:
            raise DetectorError("Failed to encode frame to JPEG for Roboflow inference")
        image_b64 = base64.b64encode(encoded.tobytes()).decode("ascii")

        payload = {
            "model_id": self._roboflow_model_id,
            "image": {"type": "base64", "value": image_b64},
            "confidence": float(self._spec.confidence_floor),
            "disable_active_learning": True,
        }

        acquired = self._inflight_guard.acquire(timeout=self._timeout_s)
        if not acquired:
            raise DetectorError(f"Roboflow inference concurrency limit busy after {self._timeout_s:.2f}s")
        try:
            resp = self._session.post(
                f"{self._endpoint}/infer/object_detection",
                json=payload,
                timeout=self._timeout_s,
                allow_redirects=False,
            )
            if 300 <= resp.status_code < 400:
                raise DetectorError(f"Roboflow inference redirect rejected (HTTP {resp.status_code})")
            resp.raise_for_status()
            data = resp.json()
        except requests.Timeout as exc:
            raise DetectorError(f"Roboflow inference timed out after {self._timeout_s:.2f}s") from exc
        except (requests.exceptions.JSONDecodeError, ValueError) as exc:
            raise InvalidOutputError(f"Invalid JSON from Roboflow inference: {exc}") from exc
        except requests.RequestException as exc:
            raise DetectorError(
                f"Roboflow inference request failed: {_sanitize_error(str(exc), self._secrets)}"
            ) from exc
        finally:
            self._inflight_guard.release()

        adapter_ms = (time.perf_counter() - t0) * 1000.0
        return self._decode_response(data, frame, adapter_ms)

    def close(self) -> None:
        if self._session is not None:
            self._session.close()
            self._session = None
        self._spec = None
