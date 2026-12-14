import unittest
import cv2
from vision import Session, transitions, detect


class VisionTest(unittest.TestCase):
    def test_occlusion_and_loss(self):
        state = Session()
        obj = dict(id=7)
        self.assertEqual(list(transitions(state, [obj], 0)), [(obj, "Appeared", 0)])
        self.assertFalse(list(transitions(state, [], 1)))
        self.assertFalse(list(transitions(state, [obj], 1.2)))
        self.assertEqual(list(transitions(state, [], 3.3)), [(obj, "Lost sight", 1.2)])
        self.assertFalse(list(transitions(state, [], 4)))

    def test_real_model_and_tracking(self):
        video = cv2.VideoCapture("public/demo.mp4")
        state = Session()
        ids = []
        try:
            for _ in range(4):
                ok, image = video.read()
                self.assertTrue(ok)
                tracks = detect(image, state.tracker, .55)
                ids.append({o["id"] for o in tracks if o["label"] in ("car", "bus")})
                for obj in tracks:
                    self.assertTrue(all(0 <= x <= 1 for x in obj["box"]))
            self.assertTrue(ids[-1] & ids[-2])
        finally:
            video.release()
