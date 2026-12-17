"""Focused contract and smoke tests for Milestone E.1 semantic dual encoder."""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

from backend.app.memory import EMBEDDING_DIM as HSV_DIM
from backend.app.memory import EMBEDDING_MODEL_ID as HSV_MODEL_ID
from backend.app.memory.semantic_encoder import (
    EncoderMetadata,
    assert_compatible_metadata,
    cosine_similarity_matrix,
    load_semantic_encoder,
    validate_and_normalize_vectors,
)


def _sample_meta(
    *,
    model_key: str = "openclip-vit-b-32-laion2b_s34b_b79k",
    checkpoint_digest: str = "abc123",
    dimension: int = 4,
    preprocess_revision: str = "prep-v1",
    tokenizer_revision: str = "tok-v1",
) -> EncoderMetadata:
    return EncoderMetadata(
        model_key=model_key,
        architecture="ViT-B-32",
        pretrained_id="laion2b_s34b_b79k",
        checkpoint_digest=checkpoint_digest,
        dimension=dimension,
        preprocess_revision=preprocess_revision,
        tokenizer_revision=tokenizer_revision,
        normalization="l2",
        license_ref="MIT",
        backend="open_clip",
        precision="float32",
        input_resolution=(224, 224),
    )


def test_hsv_namespace_preserved() -> None:
    assert HSV_MODEL_ID == "ff-spatial-hsv-v1"
    assert HSV_DIM == 64


def test_validate_and_normalize_vectors_contract() -> None:
    raw = np.array([[3.0, 4.0, 0.0, 0.0], [1.0, 1.0, 1.0, 1.0]], dtype=np.float32)
    normed = validate_and_normalize_vectors(raw, expected_count=2, expected_dim=4)
    assert normed.dtype == np.float32
    assert normed.shape == (2, 4)
    np.testing.assert_allclose(np.linalg.norm(normed, axis=1), [1.0, 1.0], atol=1e-6)
    np.testing.assert_allclose(normed[0], [0.6, 0.8, 0.0, 0.0], atol=1e-6)


@pytest.mark.parametrize(
    "bad_arr,count,dim",
    [
        (np.array([1.0, 2.0], dtype=np.float32), 1, 2),
        (np.array([[1.0, np.nan]], dtype=np.float32), 1, 2),
        (np.array([[1.0, np.inf]], dtype=np.float32), 1, 2),
        (np.array([[0.0, 0.0]], dtype=np.float32), 1, 2),
        (np.array([[1.0, 2.0]], dtype=np.float32), 2, 2),
        (np.array([[1.0, 2.0]], dtype=np.float32), 1, 3),
    ],
)
def test_validate_and_normalize_rejects_corrupt_vectors(bad_arr: np.ndarray, count: int, dim: int) -> None:
    with pytest.raises(ValueError):
        validate_and_normalize_vectors(bad_arr, expected_count=count, expected_dim=dim)


def test_metadata_compatibility_and_mismatch_rejection() -> None:
    base = _sample_meta()
    assert_compatible_metadata(base, _sample_meta())

    for field, override in (
        ("model_key", "other-model"),
        ("checkpoint_digest", "different-sha"),
        ("dimension", 8),
        ("preprocess_revision", "prep-v2"),
        ("tokenizer_revision", "tok-v2"),
    ):
        other = _sample_meta(**{field: override})
        with pytest.raises(ValueError, match="Incompatible encoder spaces"):
            assert_compatible_metadata(base, other)

        imgs = np.array([[1.0, 0.0, 0.0, 0.0]], dtype=np.float32)
        txts = np.array([[1.0, 0.0, 0.0, 0.0]], dtype=np.float32)
        with pytest.raises(ValueError, match="Incompatible encoder spaces"):
            cosine_similarity_matrix(imgs, txts, image_meta=base, text_meta=other)


@pytest.mark.skipif(
    os.environ.get("FRAMEFLUX_E1_RUN_MODEL_SMOKE") != "1",
    reason="Real dual-encoder smoke runs in the isolated Linux CPU runtime (FRAMEFLUX_E1_RUN_MODEL_SMOKE=1).",
)
@pytest.mark.parametrize("candidate", ["openclip", "siglip"])
def test_real_encoder_smoke_and_invariants(candidate: str) -> None:
    from PIL import Image

    cache_dir = Path(os.environ.get("HF_HOME", ".models/warehouse/e1/hf_cache"))
    local_only = os.environ.get("HF_HUB_OFFLINE") == "1"
    encoder = load_semantic_encoder(candidate, device="cpu", local_files_only=local_only, cache_dir=cache_dir)
    meta = encoder.model_metadata()

    assert meta.dimension > 0
    assert meta.normalization == "l2"
    assert meta.precision == "float32"
    assert meta.checkpoint_digest != "unknown"

    img_a = np.zeros((64, 64, 3), dtype=np.uint8)
    img_a[:, :, 2] = 220  # blue-tinted synthetic RGB
    img_b = Image.new("RGB", (64, 64), color=(180, 120, 60))

    # Single + repeatability
    v_a1 = encoder.encode_images([img_a])
    v_a2 = encoder.encode_images([img_a])
    assert v_a1.dtype == np.float32
    assert v_a1.shape == (1, meta.dimension)
    assert np.all(np.isfinite(v_a1))
    np.testing.assert_allclose(np.linalg.norm(v_a1, axis=1), [1.0], atol=1e-5)
    np.testing.assert_allclose(v_a1, v_a2, atol=1e-5)

    # Batch/single parity
    v_b = encoder.encode_images([img_b])
    v_batch = encoder.encode_images([img_a, img_b])
    assert v_batch.shape == (2, meta.dimension)
    np.testing.assert_allclose(v_batch[0], v_a1[0], atol=1e-5)
    np.testing.assert_allclose(v_batch[1], v_b[0], atol=1e-5)

    # Text modality + repeatability + dimension parity
    t1 = encoder.encode_texts(["blue forklift in a warehouse aisle", "wooden pallet on the floor"])
    t2 = encoder.encode_texts(["blue forklift in a warehouse aisle", "wooden pallet on the floor"])
    assert t1.dtype == np.float32
    assert t1.shape == (2, meta.dimension)
    np.testing.assert_allclose(np.linalg.norm(t1, axis=1), [1.0, 1.0], atol=1e-5)
    np.testing.assert_allclose(t1, t2, atol=1e-5)

    sims = cosine_similarity_matrix(v_batch, t1, image_meta=meta, text_meta=meta)
    assert sims.shape == (2, 2)
    assert np.all(np.isfinite(sims))

    # Invalid inputs rejected clearly
    with pytest.raises(ValueError):
        encoder.encode_images([])
    with pytest.raises(ValueError):
        encoder.encode_images([np.zeros((64, 64, 4), dtype=np.uint8)])
    with pytest.raises(ValueError):
        encoder.encode_images([Image.new("L", (64, 64))])
    with pytest.raises(ValueError):
        encoder.encode_texts([])
    with pytest.raises(ValueError):
        encoder.encode_texts(["   "])
    with pytest.raises(TypeError):
        encoder.encode_texts("blue forklift")
