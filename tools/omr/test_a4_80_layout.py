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

def test_seat_number_grid_is_four_columns_ten_rows_with_repeated_digits():
    seat = build_layout()["identity"]["seat_number"]
    assert len(seat["columns"]) == 4
    assert seat["rows"] == 10
    assert seat["digits"] == [str(n) for n in range(10)]
    assert all(list(column["rois"]) == [str(n) for n in range(10)] for column in seat["columns"])

def test_form_number_has_one_row_and_four_selectable_labels():
    form = build_layout()["identity"]["form_number"]
    assert form["labels"] == ["A", "B", "C", "D"]
    assert len(form["rois"]) == 4
    assert form["supported_label_sets"] == [["1", "2", "3", "4"], ["A", "B", "C", "D"]]

def test_layout_regions_do_not_overlap():
    validate_layout(build_layout())

def test_layout_is_not_approved():
    assert build_layout()["design"]["status"] == "DRAFT_NOT_APPROVED"
