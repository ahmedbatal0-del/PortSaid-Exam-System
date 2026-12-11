-- Initial schema only. Review, migration and security hardening are required before production.
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS faculties (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    code VARCHAR(30) NOT NULL UNIQUE,
    name_ar VARCHAR(200) NOT NULL,
    name_en VARCHAR(200),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    username VARCHAR(100) NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    full_name VARCHAR(200) NOT NULL,
    role VARCHAR(30) NOT NULL CHECK (role IN ('super_admin','university_admin','faculty_admin','exam_operator','reviewer')),
    faculty_id UUID REFERENCES faculties(id),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS students (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    student_code VARCHAR(50) NOT NULL UNIQUE,
    full_name VARCHAR(250) NOT NULL,
    faculty_id UUID NOT NULL REFERENCES faculties(id),
    academic_year VARCHAR(30),
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS exams (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    faculty_id UUID NOT NULL REFERENCES faculties(id),
    course_code VARCHAR(50),
    course_name VARCHAR(200) NOT NULL,
    exam_title VARCHAR(200) NOT NULL,
    exam_date DATE NOT NULL,
    duration_minutes INTEGER NOT NULL CHECK (duration_minutes > 0),
    total_marks NUMERIC(7,2) NOT NULL CHECK (total_marks > 0),
    question_count INTEGER NOT NULL CHECK (question_count > 0),
    answer_key JSONB NOT NULL DEFAULT '{}'::jsonb,
    status VARCHAR(20) NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','approved','open','closed','processing','published','archived')),
    created_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS scan_batches (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    exam_id UUID NOT NULL REFERENCES exams(id),
    operator_id UUID REFERENCES users(id),
    source_device VARCHAR(150),
    total_pages INTEGER NOT NULL DEFAULT 0,
    accepted_pages INTEGER NOT NULL DEFAULT 0,
    rejected_pages INTEGER NOT NULL DEFAULT 0,
    status VARCHAR(20) NOT NULL DEFAULT 'created' CHECK (status IN ('created','uploaded','processing','completed','failed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS answer_sheets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    exam_id UUID NOT NULL REFERENCES exams(id),
    student_id UUID REFERENCES students(id),
    scan_batch_id UUID REFERENCES scan_batches(id),
    image_storage_key TEXT,
    form_serial VARCHAR(80),
    omr_confidence NUMERIC(5,4),
    review_required BOOLEAN NOT NULL DEFAULT TRUE,
    status VARCHAR(20) NOT NULL DEFAULT 'received' CHECK (status IN ('received','recognized','reviewed','graded','rejected')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS scanned_answers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    answer_sheet_id UUID NOT NULL REFERENCES answer_sheets(id) ON DELETE CASCADE,
    question_number INTEGER NOT NULL CHECK (question_number > 0),
    detected_answer VARCHAR(10),
    confidence NUMERIC(5,4),
    is_ambiguous BOOLEAN NOT NULL DEFAULT FALSE,
    UNIQUE (answer_sheet_id, question_number)
);

CREATE TABLE IF NOT EXISTS exam_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    answer_sheet_id UUID NOT NULL UNIQUE REFERENCES answer_sheets(id),
    student_id UUID NOT NULL REFERENCES students(id),
    exam_id UUID NOT NULL REFERENCES exams(id),
    score NUMERIC(7,2) NOT NULL CHECK (score >= 0),
    max_score NUMERIC(7,2) NOT NULL CHECK (max_score > 0),
    grading_version VARCHAR(30) NOT NULL,
    verified_by UUID REFERENCES users(id),
    verified_at TIMESTAMPTZ,
    published_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id BIGSERIAL PRIMARY KEY,
    actor_id UUID REFERENCES users(id),
    action VARCHAR(100) NOT NULL,
    entity_type VARCHAR(80) NOT NULL,
    entity_id UUID,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_students_faculty ON students(faculty_id);
CREATE INDEX IF NOT EXISTS idx_exams_faculty_date ON exams(faculty_id, exam_date);
CREATE INDEX IF NOT EXISTS idx_sheets_exam_status ON answer_sheets(exam_id, status);
CREATE INDEX IF NOT EXISTS idx_results_exam_student ON exam_results(exam_id, student_id);
CREATE INDEX IF NOT EXISTS idx_audit_logs_created_at ON audit_logs(created_at);
