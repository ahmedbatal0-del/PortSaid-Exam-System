-- Record the actual receipt time separately from initial sheet issuance.
ALTER TABLE answer_sheets
    ADD COLUMN received_at TIMESTAMPTZ;

UPDATE answer_sheets
SET received_at = identity_verified_at
WHERE status = 'received' AND received_at IS NULL;

CREATE INDEX idx_answer_sheets_received_at
    ON answer_sheets(received_at)
    WHERE received_at IS NOT NULL;
