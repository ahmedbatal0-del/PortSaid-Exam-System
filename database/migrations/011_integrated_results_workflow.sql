-- Separate grading preparation, independent review, approval, and publication.
ALTER TABLE exam_results
    ADD COLUMN workflow_status VARCHAR(16) NOT NULL DEFAULT 'draft'
        CHECK (workflow_status IN ('draft', 'reviewed', 'approved', 'published')),
    ADD COLUMN prepared_by UUID REFERENCES users(id),
    ADD COLUMN prepared_at TIMESTAMPTZ,
    ADD COLUMN reviewed_by UUID REFERENCES users(id),
    ADD COLUMN reviewed_at TIMESTAMPTZ,
    ADD COLUMN approved_by UUID REFERENCES users(id),
    ADD COLUMN approved_at TIMESTAMPTZ,
    ADD COLUMN published_by UUID REFERENCES users(id);

-- Preserve already-published legacy records without silently promoting unpublished rows.
UPDATE exam_results
SET workflow_status = 'published'
WHERE published_at IS NOT NULL;

UPDATE exam_results
SET prepared_by = verified_by,
    prepared_at = COALESCE(verified_at, created_at)
WHERE prepared_by IS NULL;

CREATE INDEX idx_exam_results_exam_workflow
    ON exam_results(exam_id, workflow_status, student_id);

CREATE INDEX idx_exam_results_student_exam
    ON exam_results(student_id, exam_id);
