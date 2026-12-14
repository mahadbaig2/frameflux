"""Synthetic unit tests for frame normalization and coordinate transforms."""
from __future__ import annotations

import numpy as np

from vision.processing import (
    bgr_to_rgb,
    clip_and_filter_boxes,
    letterbox_frame,
    mirror_boxes_horizontally,
    normalize_boxes,
    rgb_to_bgr,
    rotate_frame,
    unletterbox_boxes,
)


def test_rgb_bgr_channel_correctness() -> None:
    rgb = np.zeros((4, 4, 3), dtype=np.uint8)
    rgb[..., 0] = 255  # Pure red in RGB
    bgr = rgb_to_bgr(rgb)
    assert bgr[0, 0].tolist() == [0, 0, 255]
    roundtrip = bgr_to_rgb(bgr)
    assert np.array_equal(roundtrip, rgb)


def test_rotation_90_180_270() -> None:
    img = np.zeros((2, 4, 3), dtype=np.uint8)
    img[0, 0] = [10, 20, 30]
    r0 = rotate_frame(img, 0)
    assert r0.shape == (2, 4, 3)
    r90 = rotate_frame(img, 90)
    assert r90.shape == (4, 2, 3)
    assert r90[0, 1].tolist() == [10, 20, 30]
    r180 = rotate_frame(img, 180)
    assert r180.shape == (2, 4, 3)
    assert r180[1, 3].tolist() == [10, 20, 30]
    r270 = rotate_frame(img, 270)
    assert r270.shape == (4, 2, 3)
    assert r270[3, 0].tolist() == [10, 20, 30]


def test_letterbox_and_unletterbox_roundtrip() -> None:
    src = np.zeros((360, 640, 3), dtype=np.uint8)
    padded, tf = letterbox_frame(src, 384, 384)
    assert padded.shape == (384, 384, 3)
    # 640x360 scaled by 384/640 = 0.6 -> 384x216, top pad = (384-216)//2 = 84
    assert tf.pad_left == 0
    assert tf.pad_top == 84

    # A box spanning [100, 50, 300, 250] in 640x360 source pixels:
    src_box = np.array([[100.0, 50.0, 300.0, 250.0]], dtype=np.float32)
    lb_box = src_box * tf.scale
    lb_box[:, [0, 2]] += tf.pad_left
    lb_box[:, [1, 3]] += tf.pad_top

    recovered = unletterbox_boxes(lb_box, tf)
    assert np.allclose(recovered, src_box, atol=1e-4)


def test_clip_and_filter_invalid_boxes() -> None:
    boxes = np.array(
        [
            [np.nan, 10.0, 50.0, 50.0],  # NaN
            [10.0, 10.0, 10.5, 40.0],  # Too narrow (<1px)
            [-20.0, -10.0, 700.0, 400.0],  # Out of bounds -> clipped
        ],
        dtype=np.float32,
    )
    scores = np.array([0.9, 0.8, 0.7], dtype=np.float32)
    cids = np.array([1, 2, 3], dtype=np.int64)

    valid_b, valid_s, valid_c, invalid_count = clip_and_filter_boxes(boxes, scores, cids, width=640, height=360)
    assert invalid_count == 2
    assert len(valid_b) == 1
    assert valid_b[0].tolist() == [0.0, 0.0, 640.0, 360.0]
    assert valid_c[0] == 3
    assert np.isclose(valid_s[0], 0.7)


def test_mirror_boxes_horizontally() -> None:
    norm = normalize_boxes(np.array([[100.0, 50.0, 200.0, 150.0]], dtype=np.float32), 1000, 500)
    mirrored = mirror_boxes_horizontally(norm)
    assert np.allclose(mirrored, np.array([[0.8, 0.1, 0.9, 0.3]], dtype=np.float32), atol=1e-5)
