def test_backend_can_import_packaged_omr_engine():
    from tools.omr.engine import analyze_image, classify_scores

    assert callable(analyze_image)
    assert classify_scores({"A": 0.8, "B": 0.01})[0] == "ANSWER"
