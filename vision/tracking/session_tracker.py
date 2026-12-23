"""Session-scoped multi-object tracking using trackers.ByteTrackTracker."""
from __future__ import annotations

import hashlib
import json
from collections import defaultdict, deque
from dataclasses import asdict, dataclass
from uuid import UUID

import supervision as sv
from trackers import ByteTrackTracker

from vision.contracts import Detection
from vision.detection import RawPredictions
from vision.processing import normalize_boxes


@dataclass(frozen=True, slots=True)
class TrackerConfig:
    """Configuration for session-scoped ByteTrack association."""

    track_activation_threshold: float = 0.25
    high_conf_det_threshold: float = 0.30
    minimum_consecutive_frames: int = 1
    lost_track_buffer: int = 30
    minimum_iou_threshold: float = 0.30
    class_smoothing: bool = False
    class_smoothing_window: int = 15
    class_switch_margin: float = 1.5

    def canonical_payload(
        self,
        *,
        display_threshold: float | None = None,
        target_fps: float | None = None,
    ) -> dict[str, object]:
        """Return canonical configuration payload for reproducible provenance hashing."""
        payload: dict[str, object] = {
            **asdict(self),
            "trackers_version": "2.7.1",
        }
        if display_threshold is not None:
            payload["display_threshold"] = float(display_threshold)
        if target_fps is not None:
            payload["target_fps"] = float(target_fps)
        return payload

    def config_hash(
        self,
        *,
        display_threshold: float | None = None,
        target_fps: float | None = None,
    ) -> str:
        """Compute deterministic SHA-256 hash of the effective tracker configuration."""
        canonical = json.dumps(
            self.canonical_payload(display_threshold=display_threshold, target_fps=target_fps),
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def hash_payload(payload: dict[str, object]) -> str:
        """Compute canonical SHA-256 hash from a stored or reconstructed config payload."""
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class SessionTracker:
    """One ByteTrackTracker instance per processing session.

    Track IDs are local to a session and never represent permanent identities.
    """

    def __init__(self, session_id: UUID, config: TrackerConfig | None = None) -> None:
        self.session_id = session_id
        self.config = config or TrackerConfig()
        self._tracker = self._build_tracker()
        self._class_names: dict[int, str] = {}
        self._class_history: dict[str, deque[tuple[int, float]]] = defaultdict(
            lambda: deque(maxlen=self.config.class_smoothing_window)
        )
        self._stable_class: dict[str, int] = {}
        self._last_seen_step: dict[str, int] = {}
        self._step: int = 0

    def _build_tracker(self) -> ByteTrackTracker:
        return ByteTrackTracker(
            track_activation_threshold=self.config.track_activation_threshold,
            high_conf_det_threshold=self.config.high_conf_det_threshold,
            minimum_consecutive_frames=self.config.minimum_consecutive_frames,
            lost_track_buffer=self.config.lost_track_buffer,
            minimum_iou_threshold=self.config.minimum_iou_threshold,
        )

    def reset(self, new_session_id: UUID | None = None) -> None:
        """Reset tracker state on source discontinuity or seek."""
        if new_session_id is not None:
            self.session_id = new_session_id
        self._tracker = self._build_tracker()
        self._class_names.clear()
        self._class_history.clear()
        self._stable_class.clear()
        self._last_seen_step.clear()
        self._step = 0

    def _prune_retired_tracks(self) -> None:
        ttl = max(1, self.config.lost_track_buffer + 5)
        expired = [tid for tid, seen in self._last_seen_step.items() if (self._step - seen) > ttl]
        for tid in expired:
            self._last_seen_step.pop(tid, None)
            self._class_history.pop(tid, None)
            self._stable_class.pop(tid, None)

    def _resolve_class_id(self, tid: str | None, raw_cid: int, score: float) -> int:
        if not self.config.class_smoothing or tid is None:
            return raw_cid
        self._last_seen_step[tid] = self._step
        history = self._class_history[tid]
        history.append((raw_cid, score))
        if tid not in self._stable_class:
            self._stable_class[tid] = raw_cid
            return raw_cid

        current_cid = self._stable_class[tid]
        if raw_cid == current_cid:
            return current_cid

        weighted: dict[int, float] = defaultdict(float)
        counts: dict[int, int] = defaultdict(int)
        for cid, conf in history:
            weighted[cid] += conf
            counts[cid] += 1

        best_cid = max(weighted, key=lambda c: weighted[c])
        if (
            best_cid != current_cid
            and counts[best_cid] >= 2
            and weighted[best_cid] >= weighted.get(current_cid, 0.0) * self.config.class_switch_margin
        ):
            self._stable_class[tid] = best_cid
            return best_cid
        return current_cid

    def update(
        self,
        predictions: RawPredictions,
        width: int,
        height: int,
        display_threshold: float = 0.30,
    ) -> list[Detection]:
        """Associate detections with session-scoped track IDs.

        Always calls tracker.update even when predictions are empty (valid blank frame).
        Never call this for skipped frames or failed inference.
        """
        for cid, label in zip(predictions.class_ids, predictions.labels, strict=False):
            self._class_names[int(cid)] = label

        if len(predictions.xyxy_px) == 0:
            sv_dets = sv.Detections.empty()
        else:
            sv_dets = sv.Detections(
                xyxy=predictions.xyxy_px,
                confidence=predictions.confidences,
                class_id=predictions.class_ids,
            )

        tracked = self._tracker.update(sv_dets)
        self._step += 1
        if len(tracked) == 0:
            self._prune_retired_tracks()
            return []

        norm_boxes = normalize_boxes(tracked.xyxy, width, height)
        results: list[Detection] = []
        for idx in range(len(tracked)):
            score = float(tracked.confidence[idx]) if tracked.confidence is not None else 0.0
            if score < display_threshold:
                continue
            cid_raw = int(tracked.class_id[idx]) if tracked.class_id is not None else 0
            tid_raw = tracked.tracker_id[idx] if tracked.tracker_id is not None else None
            tid = str(int(tid_raw)) if tid_raw is not None and int(tid_raw) >= 0 else None
            cid = self._resolve_class_id(tid, cid_raw, score)
            x1, y1, x2, y2 = (float(v) for v in norm_boxes[idx])
            if x2 <= x1 or y2 <= y1:
                continue
            label = self._class_names.get(cid, f"class_{cid}")
            results.append(
                Detection(
                    class_id=cid,
                    label=label,
                    confidence=min(1.0, max(0.0, score)),
                    xyxy=(x1, y1, x2, y2),
                    track_id=tid,
                )
            )
        self._prune_retired_tracks()
        return results
