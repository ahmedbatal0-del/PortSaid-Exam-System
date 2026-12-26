-- Keep late administrative manual-grading access separate from ordinary exam enrollment.
ALTER TABLE exam_enrollments
    DROP CONSTRAINT IF EXISTS exam_enrollments_status_check;
ALTER TABLE exam_enrollments
    ADD CONSTRAINT exam_enrollments_status_check
    CHECK (status IN ('enrolled', 'withdrawn', 'late_manual_grading'));
