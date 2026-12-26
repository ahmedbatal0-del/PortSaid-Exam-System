from io import BytesIO
from uuid import uuid4

import pytest
from fastapi import HTTPException
from starlette.datastructures import UploadFile

from backend.app.routes import import_exam_seat_assignments


def upload_csv(text: str) -> UploadFile:
    return UploadFile(filename="seat_assignments.csv", file=BytesIO(text.encode("utf-8")))


@pytest.mark.asyncio
async def test_seat_assignment_import_rejects_wrong_headers_before_database_access():
    with pytest.raises(HTTPException) as exc:
        await import_exam_seat_assignments(
            uuid4(),
            upload_csv("student_code,seat_number\n20260001,0123\n"),
            user={"id": uuid4(), "role": "university_admin"},
        )
    assert exc.value.status_code == 422
    assert "headers" in exc.value.detail


@pytest.mark.asyncio
async def test_seat_assignment_import_preserves_leading_zero_format_and_rejects_short_seat():
    with pytest.raises(HTTPException) as exc:
        await import_exam_seat_assignments(
            uuid4(),
            upload_csv("seat_number,student_code\n123,20260001\n"),
            user={"id": uuid4(), "role": "university_admin"},
        )
    assert exc.value.status_code == 422
    assert "four-digit" in exc.value.detail


@pytest.mark.asyncio
async def test_seat_assignment_import_rejects_duplicate_seat_numbers():
    with pytest.raises(HTTPException) as exc:
        await import_exam_seat_assignments(
            uuid4(),
            upload_csv("seat_number,student_code\n0123,20260001\n0123,20260002\n"),
            user={"id": uuid4(), "role": "university_admin"},
        )
    assert exc.value.status_code == 422
    assert "duplicates" in exc.value.detail


@pytest.mark.asyncio
async def test_seat_assignment_import_rejects_duplicate_student_codes():
    with pytest.raises(HTTPException) as exc:
        await import_exam_seat_assignments(
            uuid4(),
            upload_csv("seat_number,student_code\n0123,20260001\n0124,20260001\n"),
            user={"id": uuid4(), "role": "university_admin"},
        )
    assert exc.value.status_code == 422
    assert "duplicates" in exc.value.detail


@pytest.mark.asyncio
async def test_seat_assignment_import_rejects_empty_csv():
    with pytest.raises(HTTPException) as exc:
        await import_exam_seat_assignments(
            uuid4(),
            upload_csv("seat_number,student_code\n"),
            user={"id": uuid4(), "role": "university_admin"},
        )
    assert exc.value.status_code == 422
    assert "no seat assignments" in exc.value.detail
