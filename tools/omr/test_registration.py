import unittest
from unittest.mock import Mock
import cv2
import numpy as np
from registration import register_scan

class RegistrationTests(unittest.TestCase):
    def setUp(self):
        self.layout = {
            "page": {"width_mm": 210, "height_mm": 297},
            "fiducials": [
                {"id": "tl", "roi": [0.04, 0.04, 0.025, 0.025]},
                {"id": "tr", "roi": [0.935, 0.04, 0.025, 0.025]},
                {"id": "br", "roi": [0.935, 0.935, 0.025, 0.025]},
                {"id": "bl", "roi": [0.04, 0.935, 0.025, 0.025]},
            ],
            "identity": {"qr_roi": [0.72, 0.08, 0.12, 0.12]},
        }

    def _page(self):
        image = np.full((900, 640), 255, dtype=np.uint8)
        for marker in self.layout["fiducials"]:
            x, y, w, h = marker["roi"]
            cv2.rectangle(image, (int(x * 640), int(y * 900)),
                          (int((x + w) * 640), int((y + h) * 900)), 0, -1)
        cv2.rectangle(image, (465, 110), (530, 175), 0, -1)
        cv2.rectangle(image, (475, 120), (520, 165), 255, -1)
        cv2.rectangle(image, (485, 130), (495, 140), 0, -1)
        return image

    def _detector(self):
        detector = Mock()
        detector.detect.return_value = (
            True, np.array([[[465, 110], [530, 110], [530, 175], [465, 175]]], dtype=np.float32)
        )
        return detector

    def test_registers_front_facing_template(self):
        result = register_scan(self._page(), self.layout, dpi=100, qr_detector=self._detector())
        self.assertEqual(result.output_size, (827, 1169))
        self.assertEqual(result.aligned.shape, (1169, 827))
        self.assertLess(result.qr_anchor_error_px, 2.0)

    def test_rejects_missing_qr_anchor(self):
        detector = Mock()
        detector.detect.return_value = (False, None)
        with self.assertRaisesRegex(ValueError, "QR position"):
            register_scan(self._page(), self.layout, dpi=100, qr_detector=detector)

    def test_rejects_low_contrast_scan(self):
        with self.assertRaisesRegex(ValueError, "contrast"):
            register_scan(np.full((900, 640), 245, dtype=np.uint8), self.layout, dpi=100)

    def test_rejects_invalid_fiducial_count(self):
        layout = dict(self.layout)
        layout["fiducials"] = self.layout["fiducials"][:3]
        with self.assertRaisesRegex(ValueError, "exactly four"):
            register_scan(self._page(), layout, dpi=100, qr_detector=self._detector())

if __name__ == "__main__":
    unittest.main()
