import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import cv2
import numpy as np

from engine import analyze_image, classify_scores, roi_ink_ratio


class ClassificationTests(unittest.TestCase):
    def test_single_clear_mark(self):
        self.assertEqual(classify_scores({"A": 0.62, "B": 0.03, "C": 0.02, "D": 0.01})[:2],
                         ("ANSWER", "A"))

    def test_blank(self):
        self.assertEqual(classify_scores({"A": 0.02, "B": 0.03})[:2], ("BLANK", ""))

    def test_multiple(self):
        self.assertEqual(classify_scores({"A": 0.40, "B": 0.31})[:2], ("MULTIPLE", ""))

    def test_close_scores_go_to_review(self):
        self.assertEqual(classify_scores({"A": 0.20, "B": 0.17}, min_margin=0.06)[:2],
                         ("REVIEW", ""))

    def test_printed_bubble_outline_alone_is_not_counted_as_a_mark(self):
        image = np.full((100, 100), 255, dtype=np.uint8)
        cv2.circle(image, (50, 50), 39, 0, thickness=2)
        ratio = roi_ink_ratio(image, [0.0, 0.0, 1.0, 1.0], 160)
        self.assertLess(ratio, 0.18)

    def test_filled_bubble_center_is_detected(self):
        image = np.full((100, 100), 255, dtype=np.uint8)
        cv2.circle(image, (50, 50), 39, 0, thickness=2)
        cv2.ellipse(image, (50, 50), (15, 15), 0, 0, 360, 0, thickness=-1)
        ratio = roi_ink_ratio(image, [0.0, 0.0, 1.0, 1.0], 160)
        self.assertGreater(ratio, 0.18)

    def test_invalid_threshold_rejected(self):
        with self.assertRaises(ValueError):
            classify_scores({"A": 0.5}, mark_ratio_min=1.2)

    def test_marked_options_are_preserved_for_validation(self):
        layout = {"questions": [{"question_no": 1, "options": {
            "A": [0.0, 0.0, 0.5, 1.0], "B": [0.5, 0.0, 0.5, 1.0]}}]}
        with TemporaryDirectory() as tmp:
            image_path = Path(tmp) / "scan.png"
            cv2.imwrite(str(image_path), np.full((120, 120), 255, dtype=np.uint8))
            with patch("engine.roi_ink_ratio", side_effect=[0.45, 0.02]):
                rows = analyze_image(image_path, layout, "SYN-MARK")
        self.assertEqual(rows[0]["status"], "ANSWER")
        self.assertEqual(rows[0]["predicted_answer"], "A")
        self.assertEqual(rows[0]["marked_options"], "A")

    def test_registration_failure_sends_every_question_to_review(self):
        layout = {"questions": [{"question_no": 1, "options": {"A": [0.1, 0.1, 0.1, 0.1]}}]}
        with TemporaryDirectory() as tmp:
            image_path = Path(tmp) / "scan.png"
            cv2.imwrite(str(image_path), np.full((120, 120), 255, dtype=np.uint8))
            with patch("engine.register_scan", side_effect=ValueError("fiducial missing")):
                rows = analyze_image(image_path, layout, "SYN-FAIL", register_page=True)
        self.assertEqual(rows[0]["status"], "REVIEW")
        self.assertEqual(rows[0]["predicted_answer"], "")
        self.assertEqual(rows[0]["review_reason"], "fiducial missing")


if __name__ == "__main__":
    unittest.main()
