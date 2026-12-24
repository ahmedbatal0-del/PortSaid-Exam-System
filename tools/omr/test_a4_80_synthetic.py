"""Synthetic 80-question classification regression; not field validation."""
from __future__ import annotations
import unittest

try:
    from .build_a4_80_layout import build_layout
    from .engine import classify_scores
except ImportError:
    from build_a4_80_layout import build_layout
    from engine import classify_scores


class A4EightyQuestionSyntheticOMRTest(unittest.TestCase):
    def test_all_80_questions_answer_blank_and_multiple(self):
        layout = build_layout()
        self.assertEqual(len(layout["questions"]), 80)
        options = ("A", "B", "C", "D")
        for question in layout["questions"]:
            number = question["question_no"]
            answer = options[(number - 1) % 4]
            scores = {option: (0.55 if option == answer else 0.02)
                      for option in options}
            expected = ("ANSWER", answer)
            if number == 79:
                scores = {option: 0.02 for option in options}
                expected = ("BLANK", "")
            elif number == 80:
                scores = {"A": 0.55, "B": 0.02, "C": 0.55, "D": 0.02}
                expected = ("MULTIPLE", "")
            self.assertEqual(classify_scores(scores)[:2], expected,
                             msg=f"Question {number}")


if __name__ == "__main__":
    unittest.main()
