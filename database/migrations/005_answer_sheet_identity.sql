ALTER TABLE answer_sheets
    DROP CONSTRAINT IF EXISTS answer_sheets_status_check,
    ADD CONSTRAINT answer_sheets_status_check
        CHECK (status IN ('issued','received','recognized','reviewed','graded','rejected')),
    ADD COLUMN identity_token_hash BYTEA,
    ADD COLUMN identity_verified_at TIMESTAMPTZ,
    ADD COLUMN image_sha256 CHAR(64),
    ADD CONSTRAINT answer_sheets_identity_token_hash_length
        CHECK (identity_token_hash IS NULL OR octet_length(identity_token_hash) = 32),
    ADD CONSTRAINT answer_sheets_image_sha256_format
        CHECK (image_sha256 IS NULL OR image_sha256 ~ '^[0-9a-f]{64}$');

CREATE UNIQUE INDEX idx_answer_sheets_exam_student
    ON answer_sheets (exam_id, student_id)
    WHERE student_id IS NOT NULL;

CREATE UNIQUE INDEX idx_answer_sheets_identity_token_hash
    ON answer_sheets (identity_token_hash)
    WHERE identity_token_hash IS NOT NULL;
