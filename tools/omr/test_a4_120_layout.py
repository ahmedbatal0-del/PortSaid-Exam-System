from tools.omr.build_a4_120_layout import build_layout, validate_layout


def test_a4_draft_layout_has_120_questions_and_four_options():
    layout = build_layout()
    validate_layout(layout)
    assert len(layout["questions"]) == 120
    assert [q["question_no"] for q in layout["questions"]] == list(range(1, 121))
    assert all(tuple(q["options"]) == ("A", "B", "C", "D") for q in layout["questions"])


def test_a4_draft_layout_uses_three_columns_of_forty():
    layout = build_layout()
    for column in range(3):
        group = layout["questions"][column * 40:(column + 1) * 40]
        assert len(group) == 40
        centers = {
            round(roi[0] + roi[2] / 2, 6)
            for question in group
            for roi in question["options"].values()
        }
        assert len(centers) == 4


def test_a4_draft_layout_has_no_overlapping_registration_or_answer_regions():
    layout = build_layout()
    validate_layout(layout)
    regions = [(f"fiducial:{m['id']}", m["roi"]) for m in layout["fiducials"]]
    regions.append(("identity:qr", layout["identity"]["qr_roi"]))
    for question in layout["questions"]:
        for option, roi in question["options"].items():
            regions.append((f"q{question['question_no']}:{option}", roi))
    for index, (name, a) in enumerate(regions):
        ax, ay, aw, ah = a
        for other_name, b in regions[index + 1:]:
            bx, by, bw, bh = b
            assert not (
                ax < bx + bw and bx < ax + aw
                and ay < by + bh and by < ay + ah
            ), f"{name} overlaps {other_name}"


def test_a4_draft_layout_is_explicitly_not_approved():
    assert build_layout()["design"]["status"] == "DRAFT_NOT_APPROVED"
