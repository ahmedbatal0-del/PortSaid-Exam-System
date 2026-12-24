"""Full 80-question synthetic OMR regression test; not field validation."""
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

DPI = 300
WIDTH = int(round(210 / 25.4 * DPI))
HEIGHT = int(round(297 / 25.4 * DPI))
OPTIONS = ("A", "B", "C", "D")


class A4EightyQuestionSyntheticOMRTest(unittest.TestCase):
    def test_all_80_questions_answer_blank_and_multiple(self):
        layout = build_layout()
        image = np.full((HEIGHT, WIDTH), 255, dtype=np.uint8)
        expected = {}
        for question in layout["questions"]:
            number = question["question_no"]
            answer = OPTIONS[(number - 1) % 4]
            marks = [] if number == 79 else (["A", "C"] if number == 80 else [answer])
            expected[number] = (("BLANK", "") if number == 79 else
                                ("MULTIPLE", "") if number == 80 else
                                ("ANSWER", answer))
            for option, roi in question["options"].items():
                x, y, w, h = roi
                cx, cy = int(round((x + w / 2) * WIDTH)), int(round((y + h / 2) * HEIGHT))
                radius = int(round(min(w * WIDTH, h * HEIGHT) * 0.78 / 2))
                cv2.circle(image, (cx, cy), radius, 0, 2, lineType=cv2.LINE_AA)
                if option in marks:
                    cv2.circle(image, (cx, cy), max(5, int(radius * 0.62)),
                               0, -1, lineType=cv2.LINE_AA)
        image = cv2.GaussianBlur(image, (3, 3), 0.35)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic_a4_80.png"
            self.assertTrue(cv2.imwrite(str(path), image))
            predictions = analyze_image(path, layout, "SYNTHETIC-A4-80")
        self.assertEqual(len(predictions), 80)
        for row in predictions:
            number = int(row["question_no"])
            self.assertEqual((row["status"], row["predicted_answer"]), expected[number],
                             msg=f"Question {number}: {row}")


if __name__ == "__main__":
    unittest.main()
