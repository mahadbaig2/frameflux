"""Versioned local dual-encoder contract for FrameFlux E.1 semantic visual memory.

Preserves `ff-spatial-hsv-v1` in `backend/app/memory/embeddings.py` and isolates
heavy ML dependencies (`torch`, `open_clip`, `transformers`) behind lazy loaders
so this module can be imported in the core API environment without Torch.
"""
from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

EMBEDDING_NORM = "l2"
EMBEDDING_DTYPE = "float32"


@dataclass(frozen=True)
class EncoderMetadata:
    """Immutable provenance and compatibility metadata for a dual encoder."""

    model_key: str
    architecture: str
    pretrained_id: str
    checkpoint_digest: str
    dimension: int
    preprocess_revision: str
    tokenizer_revision: str
    normalization: str
    license_ref: str
    backend: str
    precision: str
    input_resolution: tuple[int, int]

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["input_resolution"] = list(self.input_resolution)
        return payload


class SemanticDualEncoder(Protocol):
    """Contract required by Milestone E.1 (§9) for dual image/text encoders."""

    def model_metadata(self) -> EncoderMetadata: ...

    def encode_images(self, images: Sequence[Any]) -> np.ndarray: ...

    def encode_texts(self, texts: Sequence[str]) -> np.ndarray: ...


def validate_and_normalize_vectors(
    vectors: np.ndarray,
    *,
    expected_count: int,
    expected_dim: int | None = None,
    eps: float = 1e-12,
) -> np.ndarray:
    """Validate finite 2D float32 vectors and apply strict L2 normalization."""
    arr = np.asarray(vectors, dtype=np.float32)
    if arr.ndim != 2:
        raise ValueError(f"Expected 2D embedding array [N, D], got shape {arr.shape}")
    if arr.shape[0] != expected_count:
        raise ValueError(f"Expected {expected_count} embeddings, got {arr.shape[0]}")
    if arr.shape[1] <= 0:
        raise ValueError(f"Embedding dimension must be positive, got {arr.shape[1]}")
    if expected_dim is not None and arr.shape[1] != expected_dim:
        raise ValueError(f"Expected embedding dimension {expected_dim}, got {arr.shape[1]}")
    if not np.all(np.isfinite(arr)):
        raise ValueError("Encoder produced non-finite (NaN or Inf) embedding values")

    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    if np.any(norms <= eps) or not np.all(np.isfinite(norms)):
        raise ValueError("Encoder produced zero-norm or non-finite-norm embedding vector")

    normalized = (arr / norms).astype(np.float32, copy=False)
    if not np.all(np.isfinite(normalized)):
        raise ValueError("L2 normalization produced non-finite values")
    return normalized


def assert_compatible_metadata(image_meta: EncoderMetadata, text_meta: EncoderMetadata) -> None:
    """Reject cross-checkpoint, cross-dimension, or preprocess-mismatched comparisons."""
    mismatches: list[str] = []
    for field in (
        "model_key",
        "checkpoint_digest",
        "dimension",
        "preprocess_revision",
        "tokenizer_revision",
        "normalization",
    ):
        left = getattr(image_meta, field)
        right = getattr(text_meta, field)
        if left != right:
            mismatches.append(f"{field}: {left!r} != {right!r}")
    if mismatches:
        raise ValueError("Incompatible encoder spaces: " + "; ".join(mismatches))


def cosine_similarity_matrix(
    image_vectors: np.ndarray,
    text_vectors: np.ndarray,
    *,
    image_meta: EncoderMetadata,
    text_meta: EncoderMetadata,
) -> np.ndarray:
    """Compute exact cosine similarity [N_img, N_txt] within a verified model space."""
    assert_compatible_metadata(image_meta, text_meta)
    img = validate_and_normalize_vectors(
        image_vectors,
        expected_count=int(np.asarray(image_vectors).shape[0]),
        expected_dim=image_meta.dimension,
    )
    txt = validate_and_normalize_vectors(
        text_vectors,
        expected_count=int(np.asarray(text_vectors).shape[0]),
        expected_dim=text_meta.dimension,
    )
    sims = np.matmul(img, txt.T).astype(np.float32, copy=False)
    return np.clip(sims, -1.0, 1.0)


def _validate_rgb_image(image: Any) -> Any:
    """Validate an RGB PIL Image or (H, W, 3) uint8 numpy array and return a PIL RGB Image."""
    from PIL import Image

    if isinstance(image, Image.Image):
        if image.width <= 0 or image.height <= 0:
            raise ValueError(f"Image has non-positive dimensions: {image.size}")
        if image.mode != "RGB":
            raise ValueError(f"Expected RGB PIL image, got mode={image.mode!r}")
        return image

    if isinstance(image, np.ndarray):
        if image.ndim != 3 or image.shape[2] != 3:
            raise ValueError(f"Expected RGB ndarray of shape (H, W, 3), got {image.shape}")
        if image.shape[0] <= 0 or image.shape[1] <= 0:
            raise ValueError(f"Image array has empty spatial dimensions: {image.shape}")
        if image.dtype != np.uint8:
            raise ValueError(f"Expected uint8 RGB ndarray, got dtype={image.dtype}")
        return Image.fromarray(image, mode="RGB")

    raise TypeError(f"Unsupported image input type {type(image).__name__}; expected PIL.Image.Image or uint8 RGB ndarray")


def _validate_texts(texts: Sequence[str]) -> list[str]:
    if isinstance(texts, (str, bytes)):
        raise TypeError("encode_texts expects a sequence of strings, not a single string")
    cleaned = list(texts)
    if not cleaned:
        raise ValueError("encode_texts requires at least one non-empty text string")
    for idx, item in enumerate(cleaned):
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"Text at index {idx} must be a non-empty string")
    return cleaned


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


class OpenCLIPEncoder:
    """OpenCLIP dual encoder loaded once in eval/no-grad mode on CPU."""

    def __init__(
        self,
        *,
        model_key: str = "openclip-vit-b-32-laion2b_s34b_b79k",
        architecture: str = "ViT-B-32",
        pretrained_id: str = "laion2b_s34b_b79k",
        hf_revision: str = "1a25a446712ba5ee05982a381eed697ef9b435cf",
        expected_checkpoint_digest: str | None = "ac4f8c4b88af6d963118cbf40ad93176d092abbedfcb752601ae1866352656e6",
        license_ref: str = "MIT (laion/CLIP-ViT-B-32-laion2B-s34B-b79K)",
        device: str = "cpu",
        local_files_only: bool = False,
        cache_dir: str | Path | None = None,
    ) -> None:
        import open_clip
        import torch
        from huggingface_hub import hf_hub_download

        self._torch = torch
        self._device = device
        cache_str = str(cache_dir) if cache_dir is not None else None

        pretrained_cfg = open_clip.get_pretrained_cfg(architecture, pretrained_id)
        hf_hub_id = pretrained_cfg.get("hf_hub", "")
        repo_id = hf_hub_id.rstrip("/") if hf_hub_id else ""

        checkpoint_path: Path | None = None
        if repo_id:
            for fname in ("open_clip_model.safetensors", "open_clip_pytorch_model.bin"):
                try:
                    downloaded = hf_hub_download(
                        repo_id=repo_id,
                        filename=fname,
                        revision=hf_revision,
                        cache_dir=cache_str,
                        local_files_only=local_files_only,
                    )
                    checkpoint_path = Path(downloaded)
                    break
                except Exception:
                    continue

        if checkpoint_path is None or not checkpoint_path.exists():
            raise FileNotFoundError(
                f"Unable to locate pinned OpenCLIP checkpoint for {repo_id!r} at revision {hf_revision!r}"
            )
        digest = _sha256_file(checkpoint_path)
        if expected_checkpoint_digest is not None and digest != expected_checkpoint_digest:
            raise ValueError(
                f"OpenCLIP checkpoint SHA-256 mismatch for {checkpoint_path}: "
                f"expected {expected_checkpoint_digest}, got {digest}"
            )

        model, _, preprocess = open_clip.create_model_and_transforms(
            architecture,
            pretrained=str(checkpoint_path),
            device=device,
            cache_dir=cache_str,
        )
        model.eval()
        for p in model.parameters():
            p.requires_grad_(False)

        tokenizer = open_clip.get_tokenizer(architecture)
        dim = int(model.text_projection.shape[1]) if hasattr(model, "text_projection") and model.text_projection is not None else int(model.visual.output_dim)
        image_size = getattr(model.visual, "image_size", (224, 224))
        if isinstance(image_size, int):
            resolution = (image_size, image_size)
        else:
            resolution = (int(image_size[0]), int(image_size[1]))

        self._model = model
        self._preprocess = preprocess
        self._tokenizer = tokenizer
        self._metadata = EncoderMetadata(
            model_key=model_key,
            architecture=architecture,
            pretrained_id=pretrained_id,
            checkpoint_digest=digest,
            dimension=dim,
            preprocess_revision=f"open_clip=={open_clip.__version__}:{architecture}:{pretrained_id}:val",
            tokenizer_revision=f"open_clip=={open_clip.__version__}:{architecture}:bpe",
            normalization=EMBEDDING_NORM,
            license_ref=license_ref,
            backend="open_clip",
            precision=EMBEDDING_DTYPE,
            input_resolution=resolution,
        )

    def model_metadata(self) -> EncoderMetadata:
        return self._metadata

    def encode_images(self, images: Sequence[Any]) -> np.ndarray:
        if isinstance(images, np.ndarray):
            raise TypeError("encode_images expects a sequence of RGB images, not a single ndarray")
        seq = list(images)
        if not seq:
            raise ValueError("encode_images requires at least one RGB image")
        pil_images = [_validate_rgb_image(img) for img in seq]
        batch = self._torch.stack([self._preprocess(img) for img in pil_images]).to(self._device)
        with self._torch.inference_mode():
            feats = self._model.encode_image(batch)
            arr = feats.detach().cpu().numpy().astype(np.float32, copy=False)
        return validate_and_normalize_vectors(arr, expected_count=len(pil_images), expected_dim=self._metadata.dimension)

    def encode_texts(self, texts: Sequence[str]) -> np.ndarray:
        cleaned = _validate_texts(texts)
        tokens = self._tokenizer(cleaned).to(self._device)
        with self._torch.inference_mode():
            feats = self._model.encode_text(tokens)
            arr = feats.detach().cpu().numpy().astype(np.float32, copy=False)
        return validate_and_normalize_vectors(arr, expected_count=len(cleaned), expected_dim=self._metadata.dimension)


class SigLIPEncoder:
    """Transformers SigLIP dual encoder loaded once in eval/no-grad mode on CPU."""

    def __init__(
        self,
        *,
        model_key: str = "siglip-base-patch16-224",
        pretrained_id: str = "google/siglip-base-patch16-224",
        hf_revision: str = "7fd15f0689c79d79e38b1c2e2e2370a7bf2761ed",
        expected_checkpoint_digest: str | None = "2c63cb7d1f2e95ba501893cbb8faeb4ea9a3af295498d35097126228659c2af8",
        license_ref: str = "Apache-2.0 (google/siglip-base-patch16-224)",
        device: str = "cpu",
        local_files_only: bool = False,
        cache_dir: str | Path | None = None,
    ) -> None:
        import torch
        import transformers
        from huggingface_hub import hf_hub_download
        from transformers import AutoModel, AutoProcessor

        self._torch = torch
        self._device = device
        cache_str = str(cache_dir) if cache_dir is not None else None

        checkpoint_path: Path | None = None
        for fname in ("model.safetensors", "pytorch_model.bin"):
            try:
                downloaded = hf_hub_download(
                    repo_id=pretrained_id,
                    filename=fname,
                    revision=hf_revision,
                    cache_dir=cache_str,
                    local_files_only=local_files_only,
                )
                checkpoint_path = Path(downloaded)
                break
            except Exception:
                continue

        if checkpoint_path is None or not checkpoint_path.exists():
            raise FileNotFoundError(
                f"Unable to locate pinned SigLIP checkpoint for {pretrained_id!r} at revision {hf_revision!r}"
            )
        digest = _sha256_file(checkpoint_path)
        if expected_checkpoint_digest is not None and digest != expected_checkpoint_digest:
            raise ValueError(
                f"SigLIP checkpoint SHA-256 mismatch for {checkpoint_path}: "
                f"expected {expected_checkpoint_digest}, got {digest}"
            )

        processor = AutoProcessor.from_pretrained(
            pretrained_id,
            revision=hf_revision,
            cache_dir=cache_str,
            local_files_only=local_files_only,
        )
        model = AutoModel.from_pretrained(
            pretrained_id,
            revision=hf_revision,
            cache_dir=cache_str,
            local_files_only=local_files_only,
        ).to(device)
        model.eval()
        for p in model.parameters():
            p.requires_grad_(False)

        img_cfg = getattr(model.config, "vision_config", None)
        img_size = int(getattr(img_cfg, "image_size", 224))
        dim = int(getattr(img_cfg, "hidden_size", 768))

        self._model = model
        self._processor = processor
        self._metadata = EncoderMetadata(
            model_key=model_key,
            architecture="SigLIP-B/16",
            pretrained_id=pretrained_id,
            checkpoint_digest=digest,
            dimension=dim,
            preprocess_revision=f"transformers=={transformers.__version__}:{pretrained_id}:processor",
            tokenizer_revision=f"transformers=={transformers.__version__}:{pretrained_id}:spiece",
            normalization=EMBEDDING_NORM,
            license_ref=license_ref,
            backend="transformers_siglip",
            precision=EMBEDDING_DTYPE,
            input_resolution=(img_size, img_size),
        )

    def model_metadata(self) -> EncoderMetadata:
        return self._metadata

    def encode_images(self, images: Sequence[Any]) -> np.ndarray:
        if isinstance(images, np.ndarray):
            raise TypeError("encode_images expects a sequence of RGB images, not a single ndarray")
        seq = list(images)
        if not seq:
            raise ValueError("encode_images requires at least one RGB image")
        pil_images = [_validate_rgb_image(img) for img in seq]
        inputs = self._processor(images=pil_images, return_tensors="pt")
        pixel_values = inputs["pixel_values"].to(self._device)
        with self._torch.inference_mode():
            feats = self._model.get_image_features(pixel_values=pixel_values)
            arr = feats.detach().cpu().numpy().astype(np.float32, copy=False)
        return validate_and_normalize_vectors(arr, expected_count=len(pil_images), expected_dim=self._metadata.dimension)

    def encode_texts(self, texts: Sequence[str]) -> np.ndarray:
        cleaned = _validate_texts(texts)
        inputs = self._processor(text=cleaned, padding="max_length", truncation=True, return_tensors="pt")
        input_ids = inputs["input_ids"].to(self._device)
        attention_mask = inputs.get("attention_mask")
        kwargs: dict[str, Any] = {"input_ids": input_ids}
        if attention_mask is not None:
            kwargs["attention_mask"] = attention_mask.to(self._device)
        with self._torch.inference_mode():
            feats = self._model.get_text_features(**kwargs)
            arr = feats.detach().cpu().numpy().astype(np.float32, copy=False)
        return validate_and_normalize_vectors(arr, expected_count=len(cleaned), expected_dim=self._metadata.dimension)


def load_semantic_encoder(
    candidate: str,
    *,
    device: str = "cpu",
    local_files_only: bool = False,
    cache_dir: str | Path | None = None,
) -> SemanticDualEncoder:
    """Factory for supported E.1 dual-encoder candidates."""
    if candidate in ("openclip", "openclip-vit-b-32-laion2b_s34b_b79k"):
        return OpenCLIPEncoder(device=device, local_files_only=local_files_only, cache_dir=cache_dir)
    if candidate in ("siglip", "siglip-base-patch16-224"):
        return SigLIPEncoder(device=device, local_files_only=local_files_only, cache_dir=cache_dir)
    raise ValueError(f"Unknown semantic encoder candidate: {candidate!r}")
