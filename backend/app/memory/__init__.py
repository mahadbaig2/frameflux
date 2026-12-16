"""Visual memory retention and embedding helpers."""
from .embeddings import EMBEDDING_DIM, EMBEDDING_MODEL_ID, compute_image_embedding, cosine_similarity
from .retention import reconcile_orphan_evidence, retain_event_clip, sweep_expired_evidence

__all__ = [
    "EMBEDDING_DIM",
    "EMBEDDING_MODEL_ID",
    "compute_image_embedding",
    "cosine_similarity",
    "reconcile_orphan_evidence",
    "retain_event_clip",
    "sweep_expired_evidence",
]
