from tools.omr.build_a4_80_layout import build_layout, validate_layout


def test_layout_has_80_questions_and_four_options_each():
    layout = build_layout()
    validate_layout(layout)
    assert len(layout["questions"]) == 80
    assert [q["question_no"] for q in layout["questions"]] == list(range(1, 81))
    assert all(tuple(q["options"]) == ("A", "B", "C", "D") for q in layout["questions"])


def test_layout_has_two_columns_of_forty():
    layout = build_layout()
    assert layout["design"]["column_start_questions"] == [1, 41]
    assert len(layout["questions"][:40]) == 40
    assert len(layout["questions"][40:]) == 40


def test_layout_regions_do_not_overlap():
    validate_layout(build_layout())


def test_layout_is_not_approved():
    assert build_layout()["design"]["status"] == "DRAFT_NOT_APPROVED"
