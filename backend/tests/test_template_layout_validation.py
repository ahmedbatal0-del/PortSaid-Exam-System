from decimal import Decimal

import pytest
from fastapi import HTTPException

from backend.app.routes import validate_template_layout


def _layout():
    return {
        "coordinate_system": "normalized",
        "page": {"width_mm": 210, "height_mm": 297},
        "fiducials": [
            {"id": "tl", "roi": [0.02, 0.02, 0.03, 0.03]},
            {"id": "tr", "roi": [0.95, 0.02, 0.03, 0.03]},
            {"id": "bl", "roi": [0.02, 0.95, 0.03, 0.03]},
            {"id": "br", "roi": [0.95, 0.95, 0.03, 0.03]},
        ],
        "identity": {"qr_roi": [0.80, 0.05, 0.15, 0.15]},
        "questions": [
            {
                "question_no": 1,
                "options": {
                    "A": [0.10, 0.30, 0.03, 0.03],
                    "B": [0.15, 0.30, 0.03, 0.03],
                },
            }
        ],
    }


def test_template_layout_accepts_exactly_four_fiducials():
    validate_template_layout(_layout(), Decimal("210"), Decimal("297"), 1)


def test_template_layout_rejects_more_than_four_fiducials_until_engine_supports_them():
    layout = _layout()
    layout["fiducials"].append({"id": "extra", "roi": [0.48, 0.02, 0.03, 0.03]})

    with pytest.raises(HTTPException) as error:
        validate_template_layout(layout, Decimal("210"), Decimal("297"), 1)

    assert error.value.status_code == 422
    assert "Exactly four" in error.value.detail
