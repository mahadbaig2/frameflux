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
from .roboflow import RoboflowInferenceAdapter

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
    "RoboflowInferenceAdapter",
    "create_detector",
]
