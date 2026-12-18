-- Evolve the legacy scan_batches table into auditable scanner sessions.
ALTER TABLE scan_batches
    ADD COLUMN IF NOT EXISTS scanner_code VARCHAR(60),
    ADD COLUMN IF NOT EXISTS scanner_model VARCHAR(160),
    ADD COLUMN IF NOT EXISTS template_id UUID REFERENCES answer_sheet_templates(id) ON DELETE RESTRICT,
    ADD COLUMN IF NOT EXISTS started_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS completed_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS failed_pages INTEGER NOT NULL DEFAULT 0;

UPDATE scan_batches
SET started_at = COALESCE(started_at, created_at),
    completed_at = CASE
        WHEN status IN ('completed', 'failed') THEN COALESCE(completed_at, created_at)
        ELSE completed_at
    END;

ALTER TABLE scan_batches
    ALTER COLUMN started_at SET DEFAULT NOW(),
    ALTER COLUMN started_at SET NOT NULL;

ALTER TABLE scan_batches
    DROP CONSTRAINT IF EXISTS scan_batches_status_check;

ALTER TABLE scan_batches
    ADD CONSTRAINT scan_batches_status_check
    CHECK (status IN ('created', 'uploaded', 'processing', 'active', 'completed', 'failed', 'cancelled'));

ALTER TABLE scan_batches
    ADD CONSTRAINT scan_batches_counters_nonnegative
    CHECK (total_pages >= 0 AND accepted_pages >= 0 AND rejected_pages >= 0 AND failed_pages >= 0);

CREATE INDEX IF NOT EXISTS idx_scan_batches_exam_status_started
    ON scan_batches(exam_id, status, started_at DESC);

CREATE INDEX IF NOT EXISTS idx_scan_batches_scanner_started
    ON scan_batches(scanner_code, started_at DESC);

CREATE INDEX IF NOT EXISTS idx_answer_sheets_scan_batch
    ON answer_sheets(scan_batch_id) WHERE scan_batch_id IS NOT NULL;
