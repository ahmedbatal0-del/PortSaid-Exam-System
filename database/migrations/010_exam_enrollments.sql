-- Explicit student-to-exam registration, separate from faculty student records.
CREATE TABLE IF NOT EXISTS exam_enrollments (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    exam_id UUID NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
    student_id UUID NOT NULL REFERENCES students(id),
    status VARCHAR(20) NOT NULL DEFAULT 'enrolled'
        CHECK (status IN ('enrolled', 'withdrawn')),
    enrolled_by UUID REFERENCES users(id),
    enrolled_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (exam_id, student_id)
);

CREATE INDEX IF NOT EXISTS idx_exam_enrollments_exam_status
    ON exam_enrollments(exam_id, status);
CREATE INDEX IF NOT EXISTS idx_exam_enrollments_student
    ON exam_enrollments(student_id, status);
