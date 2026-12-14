"""Frame normalization, color space conversion, rotation, letterboxing, and bbox math."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

import cv2
import numpy as np

from vision.contracts import TimeBase


@dataclass(frozen=True, slots=True)
class FrameInput:
    """Standardized upright RGB uint8 frame passed into the vision engine."""

    rgb: np.ndarray
    width: int
    height: int
    frame_id: int
    source_us: int
    session_id: UUID
    stream_id: UUID
    time_base: TimeBase = TimeBase.FILE_PTS
    rotation_applied_deg: Literal[0, 90, 180, 270] = 0

    def __post_init__(self) -> None:
        if self.rgb.dtype != np.uint8 or self.rgb.ndim != 3 or self.rgb.shape[2] != 3:
            raise ValueError(f"Expected upright RGB uint8 HxWx3 array, got {self.rgb.shape} {self.rgb.dtype}")
        if self.rgb.shape[0] != self.height or self.rgb.shape[1] != self.width:
            raise ValueError(
                f"Frame shape {self.rgb.shape[:2]} does not match (height={self.height}, width={self.width})"
            )


@dataclass(frozen=True, slots=True)
class LetterboxTransform:
    """Reversible letterbox parameters for mapping model coordinates back to source pixels."""

    target_width: int
    target_height: int
    source_width: int
    source_height: int
    scale: float
    pad_left: int
    pad_top: int


def bgr_to_rgb(bgr: np.ndarray) -> np.ndarray:
    """Convert BGR uint8 image (e.g. OpenCV VideoCapture) to RGB uint8."""
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)


def rgb_to_bgr(rgb: np.ndarray) -> np.ndarray:
    """Convert RGB uint8 image to BGR uint8 (e.g. OpenCV DNN / VideoWriter)."""
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def rotate_frame(image: np.ndarray, rotation_deg: Literal[0, 90, 180, 270]) -> np.ndarray:
    """Rotate image clockwise by 0, 90, 180, or 270 degrees to achieve upright orientation."""
    if rotation_deg == 0:
        return image
    if rotation_deg == 90:
        return cv2.rotate(image, cv2.ROTATE_90_CLOCKWISE)
    if rotation_deg == 180:
        return cv2.rotate(image, cv2.ROTATE_180)
    if rotation_deg == 270:
        return cv2.rotate(image, cv2.ROTATE_90_COUNTERCLOCKWISE)
    raise ValueError(f"Unsupported rotation_deg: {rotation_deg}")


def letterbox_frame(
    rgb: np.ndarray,
    target_width: int,
    target_height: int,
    pad_value: tuple[int, int, int] = (114, 114, 114),
) -> tuple[np.ndarray, LetterboxTransform]:
    """Resize RGB image preserving aspect ratio with symmetric padding."""
    src_h, src_w = rgb.shape[:2]
    scale = min(target_width / src_w, target_height / src_h)
    new_w = max(1, round(src_w * scale))
    new_h = max(1, round(src_h * scale))
    resized = cv2.resize(rgb, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
    pad_w = target_width - new_w
    pad_h = target_height - new_h
    pad_left = pad_w // 2
    pad_top = pad_h // 2
    pad_right = pad_w - pad_left
    pad_bottom = pad_h - pad_top
    padded = cv2.copyMakeBorder(
        resized,
        pad_top,
        pad_bottom,
        pad_left,
        pad_right,
        borderType=cv2.BORDER_CONSTANT,
        value=pad_value,
    )
    return padded, LetterboxTransform(
        target_width=target_width,
        target_height=target_height,
        source_width=src_w,
        source_height=src_h,
        scale=scale,
        pad_left=pad_left,
        pad_top=pad_top,
    )


def unletterbox_boxes(boxes_xyxy: np.ndarray, transform: LetterboxTransform) -> np.ndarray:
    """Map pixel xyxy boxes from letterboxed model space back to upright source pixels."""
    if boxes_xyxy.size == 0:
        return np.empty((0, 4), dtype=np.float32)
    out = boxes_xyxy.astype(np.float32, copy=True)
    out[:, [0, 2]] -= float(transform.pad_left)
    out[:, [1, 3]] -= float(transform.pad_top)
    out /= float(transform.scale)
    out[:, [0, 2]] = np.clip(out[:, [0, 2]], 0.0, float(transform.source_width))
    out[:, [1, 3]] = np.clip(out[:, [1, 3]], 0.0, float(transform.source_height))
    return out


def clip_and_filter_boxes(
    boxes_xyxy: np.ndarray,
    scores: np.ndarray,
    class_ids: np.ndarray,
    width: int,
    height: int,
    min_box_px: float = 1.0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    """Reject NaN/Inf/degenerate boxes and clip valid boxes to [0, width] x [0, height].

    Returns (valid_boxes, valid_scores, valid_class_ids, invalid_count).
    """
    if len(boxes_xyxy) == 0:
        return (
            np.empty((0, 4), dtype=np.float32),
            np.empty((0,), dtype=np.float32),
            np.empty((0,), dtype=np.int64),
            0,
        )

    boxes = np.asarray(boxes_xyxy, dtype=np.float32).reshape(-1, 4)
    sc = np.asarray(scores, dtype=np.float32).reshape(-1)
    cids = np.asarray(class_ids, dtype=np.int64).reshape(-1)

    finite_mask = np.isfinite(boxes).all(axis=1) & np.isfinite(sc) & (sc >= 0.0) & (sc <= 1.0)
    boxes = boxes[finite_mask]
    sc = sc[finite_mask]
    cids = cids[finite_mask]
    invalid_count = int((~finite_mask).sum())

    if len(boxes) == 0:
        return boxes, sc, cids, invalid_count

    boxes[:, [0, 2]] = np.clip(boxes[:, [0, 2]], 0.0, float(width))
    boxes[:, [1, 3]] = np.clip(boxes[:, [1, 3]], 0.0, float(height))

    geom_mask = (boxes[:, 2] - boxes[:, 0] >= min_box_px) & (boxes[:, 3] - boxes[:, 1] >= min_box_px)
    invalid_count += int((~geom_mask).sum())
    return boxes[geom_mask], sc[geom_mask], cids[geom_mask], invalid_count


def normalize_boxes(boxes_xyxy: np.ndarray, width: int, height: int) -> np.ndarray:
    """Convert pixel xyxy boxes to normalized [0, 1] coordinates."""
    if len(boxes_xyxy) == 0:
        return np.empty((0, 4), dtype=np.float32)
    norm = boxes_xyxy.astype(np.float32, copy=True)
    norm[:, [0, 2]] /= float(width)
    norm[:, [1, 3]] /= float(height)
    return np.clip(norm, 0.0, 1.0)


def mirror_boxes_horizontally(boxes_xyxy_norm: np.ndarray) -> np.ndarray:
    """Mirror normalized [0, 1] xyxy boxes horizontally (for mirrored webcam previews)."""
    if len(boxes_xyxy_norm) == 0:
        return np.empty((0, 4), dtype=np.float32)
    out = boxes_xyxy_norm.astype(np.float32, copy=True)
    x1 = 1.0 - out[:, 2]
    x2 = 1.0 - out[:, 0]
    out[:, 0] = x1
    out[:, 2] = x2
    return np.clip(out, 0.0, 1.0)
