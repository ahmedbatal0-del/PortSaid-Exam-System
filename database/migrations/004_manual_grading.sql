ALTER TABLE scanned_answers
    ADD COLUMN IF NOT EXISTS reviewed_answer VARCHAR(10),
    ADD COLUMN IF NOT EXISTS reviewed_by UUID REFERENCES users(id),
    ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ;
