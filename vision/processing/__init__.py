"""Frame normalization and coordinate utilities."""
from .frame import (
    FrameInput,
    LetterboxTransform,
    bgr_to_rgb,
    clip_and_filter_boxes,
    letterbox_frame,
    mirror_boxes_horizontally,
    normalize_boxes,
    rgb_to_bgr,
    rotate_frame,
    unletterbox_boxes,
)

__all__ = [
    "FrameInput",
    "LetterboxTransform",
    "bgr_to_rgb",
    "clip_and_filter_boxes",
    "letterbox_frame",
    "mirror_boxes_horizontally",
    "normalize_boxes",
    "rgb_to_bgr",
    "rotate_frame",
    "unletterbox_boxes",
]
