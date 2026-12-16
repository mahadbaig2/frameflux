"""Deterministic, versioned visual embeddings for evidence similarity search."""
from __future__ import annotations

import math

import cv2
import numpy as np

EMBEDDING_MODEL_ID = "ff-spatial-hsv-v1"
EMBEDDING_DIM = 64
EMBEDDING_NORM = "l2"


def compute_image_embedding(bgr: np.ndarray) -> list[float]:
    """Compute a 64-dim L2-normalized spatial HSV+edge descriptor from a BGR frame."""
    resized = cv2.resize(bgr, (64, 64), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(resized, cv2.COLOR_BGR2HSV)

    # 4 quadrants x (8 H bins + 4 S bins + 4 V bins) = 64 dims
    vec: list[float] = []
    for qy in (0, 32):
        for qx in (0, 32):
            patch = hsv[qy : qy + 32, qx : qx + 32]
            h_hist = cv2.calcHist([patch], [0], None, [8], [0, 180]).flatten()
            s_hist = cv2.calcHist([patch], [1], None, [4], [0, 256]).flatten()
            v_hist = cv2.calcHist([patch], [2], None, [4], [0, 256]).flatten()
            vec.extend(h_hist.tolist())
            vec.extend(s_hist.tolist())
            vec.extend(v_hist.tolist())

    norm = math.sqrt(sum(x * x for x in vec)) or 1.0
    return [round(x / norm, 6) for x in vec]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Exact cosine similarity for L2-normalized vectors of matching dimension."""
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    return max(-1.0, min(1.0, dot))
