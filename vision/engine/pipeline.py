"""Application-independent FrameFlux VisionEngine."""
from __future__ import annotations

import time
from dataclasses import dataclass
from uuid import UUID, uuid4

from vision.contracts import (
    Detection,
    PredictionMessage,
    TemporalEventContract,
)
from vision.detection import (
    DetectorAdapter,
    ModelSpecification,
    create_detector,
    resolve_detector_release_id,
)
from vision.events import TemporalEventEngine, TemporalRuleConfig
from vision.processing import FrameInput, normalize_boxes
from vision.tracking import SessionTracker, TrackerConfig


@dataclass(frozen=True, slots=True)
class EngineResult:
    """Output of processing a single frame through VisionEngine."""

    prediction: PredictionMessage
    events: list[TemporalEventContract]
    invalid_box_count: int = 0


class VisionEngine:
    """Reusable video intelligence engine independent of HTTP/UI frameworks."""

    def __init__(
        self,
        stream_id: UUID,
        session_id: UUID,
        detector: DetectorAdapter,
        display_threshold: float = 0.50,
        config_revision: int = 1,
        enable_tracking: bool = True,
        tracker_config: TrackerConfig | None = None,
        rule_config: TemporalRuleConfig | None = None,
        detector_release_id: str | None = None,
        target_fps: float | None = None,
    ) -> None:
        self.stream_id = stream_id
        self.session_id = session_id
        self.detector = detector
        self.display_threshold = display_threshold
        self.config_revision = config_revision
        self.enable_tracking = enable_tracking
        resolved_release_id = (
            detector_release_id
            if detector_release_id is not None
            else resolve_detector_release_id(detector.model_id, detector.model_version)
        )
        self.detector_release_id = resolved_release_id
        self.target_fps = target_fps
        self.tracker = SessionTracker(session_id=session_id, config=tracker_config) if enable_tracking else None
        self.tracker_config_hash = (
            self.tracker.config.config_hash(display_threshold=display_threshold, target_fps=target_fps)
            if self.tracker is not None
            else None
        )
        self.event_engine = TemporalEventEngine(
            stream_id=stream_id,
            session_id=session_id,
            model_id=detector.model_id,
            model_version=detector.model_version,
            config=rule_config,
            tracker_config_hash=self.tracker_config_hash,
            detector_release_id=resolved_release_id,
        )
        self.rule_config_hash = self.event_engine.config.config_hash()

    @classmethod
    def from_model_id(
        cls,
        model_id: str = "rfdetr-nano",
        device: str = "cpu",
        display_threshold: float = 0.50,
        confidence_floor: float = 0.20,
        enable_tracking: bool = True,
        stream_id: UUID | None = None,
        session_id: UUID | None = None,
        tracker_config: TrackerConfig | None = None,
        detector_release_id: str | None = None,
        target_fps: float | None = None,
        extra: dict | None = None,
    ) -> VisionEngine:
        spec = ModelSpecification(
            model_id=model_id,
            device=device,
            confidence_floor=min(confidence_floor, display_threshold),
            extra=dict(extra or {}),
        )
        detector = create_detector(spec)
        if tracker_config is None:
            tracker_cfg = (
                TrackerConfig(class_smoothing=True)
                if model_id.lower() == "warehouse-loco"
                else TrackerConfig()
            )
        else:
            tracker_cfg = tracker_config
        return cls(
            stream_id=stream_id or uuid4(),
            session_id=session_id or uuid4(),
            detector=detector,
            display_threshold=display_threshold,
            enable_tracking=enable_tracking,
            tracker_config=tracker_cfg,
            detector_release_id=detector_release_id,
            target_fps=target_fps,
        )

    def reset_session(self, new_session_id: UUID | None = None) -> list[TemporalEventContract]:
        """Reset tracking and temporal state on seek or source discontinuity."""
        sid = new_session_id or uuid4()
        closed_events = self.event_engine.close_session(source_us=0)
        self.session_id = sid
        if self.tracker is not None:
            self.tracker.reset(sid)
        self.event_engine = TemporalEventEngine(
            stream_id=self.stream_id,
            session_id=sid,
            model_id=self.detector.model_id,
            model_version=self.detector.model_version,
            config=self.event_engine.config,
            zones=self.event_engine.zones,
            lines=self.event_engine.lines,
            tracker_config_hash=self.tracker_config_hash,
            detector_release_id=self.detector_release_id,
        )
        return closed_events

    def process_frame(self, frame: FrameInput) -> EngineResult:
        """Run detection, tracking, and temporal event evaluation on one frame."""
        t0 = time.perf_counter()
        raw = self.detector.predict(frame)

        if self.tracker is not None:
            detections = self.tracker.update(
                raw,
                width=frame.width,
                height=frame.height,
                display_threshold=self.display_threshold,
            )
        else:
            norm = normalize_boxes(raw.xyxy_px, frame.width, frame.height)
            detections = []
            for idx in range(len(norm)):
                score = float(raw.confidences[idx])
                if score < self.display_threshold:
                    continue
                x1, y1, x2, y2 = (float(v) for v in norm[idx])
                if x2 <= x1 or y2 <= y1:
                    continue
                detections.append(
                    Detection(
                        class_id=int(raw.class_ids[idx]),
                        label=raw.labels[idx],
                        confidence=score,
                        xyxy=(x1, y1, x2, y2),
                        track_id=None,
                    )
                )

        events = self.event_engine.update(detections, source_us=frame.source_us)
        processing_ms = (time.perf_counter() - t0) * 1000.0

        prediction = PredictionMessage(
            stream_id=self.stream_id,
            session_id=self.session_id,
            frame_id=frame.frame_id,
            source_us=frame.source_us,
            time_base=frame.time_base,
            inference_ms=round(raw.inference_ms, 2),
            processing_ms=round(processing_ms, 2),
            width=frame.width,
            height=frame.height,
            rotation_applied_deg=frame.rotation_applied_deg,
            model_id=raw.model_id,
            model_version=raw.model_version,
            device=raw.device,
            config_revision=self.config_revision,
            tracker_config_hash=self.tracker_config_hash,
            detector_release_id=self.detector_release_id,
            objects=detections,
        )
        return EngineResult(
            prediction=prediction,
            events=events,
            invalid_box_count=raw.invalid_box_count,
        )

    def close(self) -> None:
        self.detector.close()
