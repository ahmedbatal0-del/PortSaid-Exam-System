-- Phase 4.1: versioned answer-form templates and auditable scan intake metadata.
-- This migration does not store image bytes or enable production scanning.
CREATE TABLE IF NOT EXISTS exam_form_templates (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    exam_id UUID NOT NULL REFERENCES exams(id) ON DELETE RESTRICT,
    template_code VARCHAR(80) NOT NULL,
    version_number INTEGER NOT NULL CHECK (version_number > 0),
    layout JSONB NOT NULL,
    layout_sha256 CHAR(64) NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT FALSE,
    created_by UUID REFERENCES users(id),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_exam_form_template_code_version UNIQUE (exam_id, template_code, version_number),
    CONSTRAINT uq_exam_form_template_id_exam UNIQUE (id, exam_id),
    CONSTRAINT ck_exam_form_template_layout_object CHECK (jsonb_typeof(layout) = 'object'),
    CONSTRAINT ck_exam_form_template_sha256 CHECK (layout_sha256 ~ '^[0-9a-f]{64}$')
);
ALTER TABLE answer_sheets
    ADD COLUMN IF NOT EXISTS form_template_id UUID,
    ADD COLUMN IF NOT EXISTS intake_status VARCHAR(20) NOT NULL DEFAULT 'pending',
    ADD COLUMN IF NOT EXISTS original_image_sha256 CHAR(64),
    ADD COLUMN IF NOT EXISTS source_filename VARCHAR(255),
    ADD COLUMN IF NOT EXISTS page_number INTEGER,
    ADD COLUMN IF NOT EXISTS received_at TIMESTAMPTZ;
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'fk_answer_sheets_form_template_exam' AND conrelid = 'answer_sheets'::regclass) THEN
        ALTER TABLE answer_sheets ADD CONSTRAINT fk_answer_sheets_form_template_exam
        FOREIGN KEY (form_template_id, exam_id) REFERENCES exam_form_templates (id, exam_id) ON DELETE RESTRICT;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_answer_sheets_intake_status' AND conrelid = 'answer_sheets'::regclass) THEN
        ALTER TABLE answer_sheets ADD CONSTRAINT ck_answer_sheets_intake_status
        CHECK (intake_status IN ('pending', 'validated', 'rejected', 'needs_review'));
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_answer_sheets_image_sha256' AND conrelid = 'answer_sheets'::regclass) THEN
        ALTER TABLE answer_sheets ADD CONSTRAINT ck_answer_sheets_image_sha256
        CHECK (original_image_sha256 IS NULL OR original_image_sha256 ~ '^[0-9a-f]{64}$');
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_answer_sheets_page_number' AND conrelid = 'answer_sheets'::regclass) THEN
        ALTER TABLE answer_sheets ADD CONSTRAINT ck_answer_sheets_page_number
        CHECK (page_number IS NULL OR page_number > 0);
    END IF;
END $$;
CREATE UNIQUE INDEX IF NOT EXISTS uq_answer_sheets_exam_form_serial
    ON answer_sheets (exam_id, form_serial) WHERE form_serial IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_form_templates_exam_active ON exam_form_templates (exam_id, is_active);
CREATE INDEX IF NOT EXISTS idx_answer_sheets_batch_intake ON answer_sheets (scan_batch_id, intake_status);
