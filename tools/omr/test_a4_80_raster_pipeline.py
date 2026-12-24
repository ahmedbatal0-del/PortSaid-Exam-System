"""End-to-end synthetic raster test for the A4 80-question OMR pipeline.

This exercises image loading, ROI measurement and classification on a generated
300-DPI-like raster. It is synthetic regression coverage, not field validation.
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

try:
    from .build_a4_80_layout import build_layout
    from .engine import analyze_image
except ImportError:
    from build_a4_80_layout import build_layout
    from engine import analyze_image


class A4EightyQuestionRasterPipelineTest(unittest.TestCase):
    def test_full_page_raster_reads_80_answers_blank_and_multiple(self):
        layout = build_layout()
        width, height = 2480, 3508  # A4 at approximately 300 DPI
        image = np.full((height, width), 255, dtype=np.uint8)
        expected = {}

        def fill_roi(roi):
            x, y, w, h = roi
            cx = int(round((x + w / 2) * width))
            cy = int(round((y + h / 2) * height))
            rx = max(2, int(round(w * width * 0.20)))
            ry = max(2, int(round(h * height * 0.20)))
            cv2.ellipse(image, (cx, cy), (rx, ry), 0, 0, 360, 0, -1)

        # Synthetic identity: seat number 1234 and form A.
        for column, selected_digit in zip(layout["identity"]["seat_number"]["columns"], "1234"):
            for digit, roi in column["rois"].items():
                if digit == selected_digit:
                    fill_roi(roi)
        for label, roi in layout["identity"]["form_number"]["rois"].items():
            if label == "A":
                fill_roi(roi)

        for question in layout["questions"]:
            number = question["question_no"]
            options = question["options"]
            answer = ("A", "B", "C", "D")[(number - 1) % 4]
            if number == 79:
                expected[number] = ("BLANK", "")
            elif number == 80:
                fill_roi(options["A"])
                fill_roi(options["C"])
                expected[number] = ("MULTIPLE", "")
            else:
                fill_roi(options[answer])
                expected[number] = ("ANSWER", answer)

        with tempfile.TemporaryDirectory() as temp_dir:
            image_path = Path(temp_dir) / "synthetic_a4_80.png"
            self.assertTrue(cv2.imwrite(str(image_path), image))
            rows = analyze_image(
                image_path=image_path,
                layout=layout,
                sheet_id="SYNTHETIC-80Q",
                dark_pixel_threshold=160,
                mark_ratio_min=0.18,
                min_margin=0.06,
                register_page=False,
            )

        self.assertEqual(len(rows), 80)
        self.assertTrue(all(row["seat_number"] == "1234" for row in rows))
        self.assertTrue(all(row["form_number"] == "A" for row in rows))
        self.assertTrue(all(row["identity_status"] == "OK" for row in rows))
        for row in rows:
            number = int(row["question_no"])
            self.assertEqual(
                (row["status"], row["predicted_answer"]),
                expected[number],
                msg=f"Question {number}: {row}",
            )


if __name__ == "__main__":
    unittest.main()
