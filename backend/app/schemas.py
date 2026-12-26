from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field


class FacultyCreate(BaseModel):
    code: str = Field(min_length=2, max_length=30)
    name_ar: str = Field(min_length=2, max_length=200)
    name_en: str | None = Field(default=None, max_length=200)


class StudentCreate(BaseModel):
    student_code: str = Field(min_length=1, max_length=50)
    full_name: str = Field(min_length=2, max_length=250)
    faculty_id: UUID
    academic_year: str | None = Field(default=None, max_length=30)


class ExamCreate(BaseModel):
    faculty_id: UUID
    course_code: str | None = Field(default=None, max_length=50)
    course_name: str = Field(min_length=2, max_length=200)
    exam_title: str = Field(min_length=2, max_length=200)
    exam_date: date
    duration_minutes: int = Field(gt=0, le=600)
    total_marks: Decimal = Field(gt=0, le=10000)
    question_count: int = Field(gt=0, le=500)
    answer_key: dict[str, str] = Field(default_factory=dict)
    answer_sheet_template_id: UUID | None = None


class AnswerSheetTemplateCreate(BaseModel):
    template_code: str = Field(min_length=2, max_length=40, pattern=r"^[A-Z0-9][A-Z0-9_-]*$")
    version: int = Field(gt=0, le=9999)
    display_name: str = Field(min_length=2, max_length=160)
    page_width_mm: Decimal = Field(gt=0, le=1000)
    page_height_mm: Decimal = Field(gt=0, le=1000)
    orientation: Literal["portrait", "landscape"]
    reference_dpi: int = Field(ge=150, le=600)
    layout: dict[str, Any] = Field(min_length=1)


class AnswerKeyUpdate(BaseModel):
    answer_key: dict[str, str] = Field(min_length=1)
    question_marks: dict[str, Decimal] = Field(min_length=1)


class ExamStatusUpdate(BaseModel):
    status: Literal["approved", "open", "closed"]



class ScannerSessionCreate(BaseModel):
    scanner_code: str = Field(min_length=2, max_length=60, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
    scanner_model: str = Field(min_length=2, max_length=160)
    source_device: str | None = Field(default=None, max_length=150)


class OMRReviewDecision(BaseModel):
    decision: Literal["accepted", "corrected", "marked_blank"]
    answer: str | None = Field(default=None, max_length=10)
    note: str | None = Field(default=None, max_length=1000)

class ManualGradeCreate(BaseModel):
    student_id: UUID
    answers: dict[str, str | None] = Field(min_length=1)


class AnswerSheetIdentityCreate(BaseModel):
    student_id: UUID


class ExamOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    faculty_id: UUID
    course_code: str | None
    course_name: str
    exam_title: str
    exam_date: date
    duration_minutes: int
    total_marks: Decimal
    question_count: int
    status: str
    created_at: datetime


class Message(BaseModel):
    message: str
    data: dict[str, Any] | None = None


class ExamEnrollmentCreate(BaseModel):
    student_ids: list[UUID] = Field(min_length=1, max_length=5000)


class LateExamEnrollmentCreate(BaseModel):
    student_id: UUID
    reason: str = Field(min_length=10, max_length=1000)
