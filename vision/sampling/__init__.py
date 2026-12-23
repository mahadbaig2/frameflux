"""VL.2 reusable ordered clip frame sampler."""
from .clip_sampler import (
    ClipSampleRequest,
    ClipSampleResult,
    DiscontinuityRecord,
    SampledFrame,
    sample_clip_frames,
)

__all__ = [
    "ClipSampleRequest",
    "ClipSampleResult",
    "DiscontinuityRecord",
    "SampledFrame",
    "sample_clip_frames",
]
