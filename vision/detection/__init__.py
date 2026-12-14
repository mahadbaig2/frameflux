"""Detector adapters and registry."""
from .adapters import (
    VOC_LABELS,
    DetectorAdapter,
    DetectorError,
    InvalidOutputError,
    MissingArtifactError,
    MobileNetSSDAdapter,
    ModelCapabilities,
    ModelSpecification,
    RawPredictions,
    RFDETRNanoAdapter,
    create_detector,
)

__all__ = [
    "VOC_LABELS",
    "DetectorAdapter",
    "DetectorError",
    "InvalidOutputError",
    "MissingArtifactError",
    "MobileNetSSDAdapter",
    "ModelCapabilities",
    "ModelSpecification",
    "RFDETRNanoAdapter",
    "RawPredictions",
    "create_detector",
]
