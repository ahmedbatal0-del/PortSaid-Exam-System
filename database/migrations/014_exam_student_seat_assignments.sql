-- Exam-specific seat numbers are mapped to persistent student records.
-- A seat number is not a permanent student identifier and may be reused in another exam.
CREATE TABLE IF NOT EXISTS exam_student_seat_assignments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    exam_id UUID NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
    student_id UUID NOT NULL REFERENCES students(id),
    seat_number VARCHAR(4) NOT NULL CHECK (seat_number ~ '^[0-9]{4}$'),
    assigned_by UUID REFERENCES users(id),
    assigned_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (exam_id, seat_number),
    UNIQUE (exam_id, student_id)
);

CREATE INDEX IF NOT EXISTS idx_exam_seat_assignments_student
    ON exam_student_seat_assignments(student_id, exam_id);

