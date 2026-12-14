-- Durable OMR runs and human-review history. No exam grades are created here.
CREATE TABLE omr_processing_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    answer_sheet_id UUID NOT NULL REFERENCES answer_sheets(id) ON DELETE RESTRICT,
    template_id UUID NOT NULL REFERENCES answer_sheet_templates(id) ON DELETE RESTRICT,
    template_layout_sha256 CHAR(64) NOT NULL
        CHECK (template_layout_sha256 ~ '^[0-9a-f]{64}$'),
    image_sha256 CHAR(64) NOT NULL
        CHECK (image_sha256 ~ '^[0-9a-f]{64}$'),
    engine_version VARCHAR(40) NOT NULL,
    processing_status VARCHAR(20) NOT NULL
        CHECK (processing_status IN ('running','completed','review_required','failed')),
    question_count INTEGER NOT NULL CHECK (question_count > 0),
    error_code VARCHAR(80),
    error_message TEXT,
    started_by UUID REFERENCES users(id),
    started_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CHECK (
        (processing_status = 'running' AND completed_at IS NULL)
        OR (processing_status <> 'running' AND completed_at IS NOT NULL)
    )
);

CREATE INDEX idx_omr_runs_sheet_created
    ON omr_processing_runs(answer_sheet_id, created_at DESC);
CREATE INDEX idx_omr_runs_status_created
    ON omr_processing_runs(processing_status, created_at DESC);
CREATE UNIQUE INDEX idx_omr_one_running_per_sheet
    ON omr_processing_runs(answer_sheet_id)
    WHERE processing_status = 'running';

CREATE TABLE omr_question_results (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id UUID NOT NULL REFERENCES omr_processing_runs(id) ON DELETE RESTRICT,
    question_number INTEGER NOT NULL CHECK (question_number > 0),
    predicted_answer VARCHAR(10),
    confidence NUMERIC(6,5) NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    result_status VARCHAR(12) NOT NULL
        CHECK (result_status IN ('ANSWER','BLANK','MULTIPLE','REVIEW')),
    review_reason TEXT,
    reviewed_answer VARCHAR(10),
    reviewed_by UUID REFERENCES users(id),
    reviewed_at TIMESTAMPTZ,
    review_note TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (run_id, question_number),
    CHECK (
        (reviewed_answer IS NULL AND reviewed_by IS NULL AND reviewed_at IS NULL)
        OR (reviewed_answer IS NOT NULL AND reviewed_by IS NOT NULL AND reviewed_at IS NOT NULL)
    )
);

CREATE INDEX idx_omr_question_review_queue
    ON omr_question_results(result_status, reviewed_at, run_id);
CREATE INDEX idx_omr_question_run
    ON omr_question_results(run_id, question_number);

CREATE TABLE omr_review_events (
    id BIGSERIAL PRIMARY KEY,
    question_result_id UUID NOT NULL
        REFERENCES omr_question_results(id) ON DELETE RESTRICT,
    reviewer_id UUID NOT NULL REFERENCES users(id),
    previous_answer VARCHAR(10),
    new_answer VARCHAR(10),
    decision VARCHAR(16) NOT NULL
        CHECK (decision IN ('accepted','corrected','marked_blank')),
    note TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_omr_review_events_result_created
    ON omr_review_events(question_result_id, created_at DESC);

-- OMR records remain separate from scanned_answers and exam_results.
-- Final grading must be a distinct, authorized workflow after human review.
