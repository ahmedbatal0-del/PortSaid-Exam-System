-- Persist OMR-read identity bubbles as supplemental metadata on each processing run.
-- The QR identity token remains the authoritative answer-sheet identity.
ALTER TABLE omr_processing_runs
    ADD COLUMN detected_seat_number VARCHAR(4),
    ADD COLUMN detected_form_number VARCHAR(1),
    ADD COLUMN identity_status VARCHAR(20) NOT NULL DEFAULT 'NOT_CONFIGURED',
    ADD CONSTRAINT omr_run_identity_status_check
        CHECK (identity_status IN ('NOT_CONFIGURED', 'OK', 'REVIEW')),
    ADD CONSTRAINT omr_run_detected_seat_number_format
        CHECK (detected_seat_number IS NULL OR detected_seat_number ~ '^[0-9]{4}$'),
    ADD CONSTRAINT omr_run_detected_form_number_format
        CHECK (detected_form_number IS NULL OR detected_form_number IN ('A','B','C','D','1','2','3','4')),
    ADD CONSTRAINT omr_run_identity_ok_requires_values
        CHECK (identity_status <> 'OK' OR
               (detected_seat_number IS NOT NULL AND detected_form_number IS NOT NULL));
