from tools.omr.build_a4_60_layout import build_layout, validate_layout


def test_layout_has_60_questions_and_four_options_each():
    layout = build_layout()
    validate_layout(layout)
    assert len(layout["questions"]) == 60
    assert [q["question_no"] for q in layout["questions"]] == list(range(1, 61))
    assert all(tuple(q["options"]) == ("A", "B", "C", "D") for q in layout["questions"])


def test_layout_has_two_columns_of_thirty():
    layout = build_layout()
    assert layout["design"]["column_start_questions"] == [1, 31]
    for start in (1, 31):
        group = layout["questions"][start - 1:start + 29]
        assert len(group) == 30
        assert len({round(roi[0] + roi[2] / 2, 6)
                    for q in group for roi in q["options"].values()}) == 4


def test_all_answer_regions_are_disjoint_from_each_other_and_qr_markers():
    layout = build_layout()
    validate_layout(layout)


def test_layout_is_not_approved():
    assert build_layout()["design"]["status"] == "DRAFT_NOT_APPROVED"
