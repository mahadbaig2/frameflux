"""Regression for warehouse ONNX box decoding with class-aware suppression."""
from uuid import uuid4

import numpy as np

from vision.detection.warehouse import WarehouseDetector
from vision.processing import FrameInput


def test_loco_maps_padded_boxes_and_keeps_overlapping_classes():
    output = np.zeros((1, 9, 8400), dtype=np.float32)
    # 640 x 320 source has 160 pixels of vertical padding on each side.
    output[0, :4, :3] = np.array([[320, 320, 100, 160]] * 3).T
    output[0, 5, 0] = .9
    output[0, 5, 1] = .8
    output[0, 6, 2] = .85

    class Runtime:
        def run(self, _, inputs):
            assert inputs["images"].shape == (1, 3, 640, 640)
            return [output]

    detector = WarehouseDetector()
    detector._session = Runtime()
    image = np.zeros((320, 640, 3), dtype=np.uint8)
    result = detector.predict(FrameInput(image, 640, 320, 0, 0, uuid4(), uuid4()))
    assert result.labels == ["forklift", "pallet"]
    np.testing.assert_allclose(result.xyxy_px, [[270, 80, 370, 240]] * 2)
    np.testing.assert_allclose(result.confidences, [.9, .85])
