import unittest

from engine import classify_scores


class ClassificationTests(unittest.TestCase):
    def test_single_clear_mark(self):
        self.assertEqual(classify_scores({"A": 0.62, "B": 0.03, "C": 0.02, "D": 0.01})[:2],
                         ("ANSWER", "A"))

    def test_blank(self):
        self.assertEqual(classify_scores({"A": 0.02, "B": 0.03})[:2], ("BLANK", ""))

    def test_multiple(self):
        self.assertEqual(classify_scores({"A": 0.40, "B": 0.31})[:2], ("MULTIPLE", ""))

    def test_close_scores_go_to_review(self):
        self.assertEqual(classify_scores({"A": 0.25, "B": 0.22}, min_margin=0.06)[:2],
                         ("REVIEW", ""))

    def test_invalid_threshold_rejected(self):
        with self.assertRaises(ValueError):
            classify_scores({"A": 0.5}, mark_ratio_min=1.2)


if __name__ == "__main__":
    unittest.main()
