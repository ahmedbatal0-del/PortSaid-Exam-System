-- Versioned, immutable answer-sheet template registry and exam/sheet binding.
CREATE TABLE answer_sheet_templates (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    template_code VARCHAR(40) NOT NULL,
    version INTEGER NOT NULL CHECK (version > 0),
    display_name VARCHAR(160) NOT NULL,
    page_width_mm NUMERIC(7,2) NOT NULL CHECK (page_width_mm > 0),
    page_height_mm NUMERIC(7,2) NOT NULL CHECK (page_height_mm > 0),
    orientation VARCHAR(12) NOT NULL CHECK (orientation IN ('portrait','landscape')),
    reference_dpi INTEGER NOT NULL CHECK (reference_dpi BETWEEN 150 AND 600),
    layout JSONB NOT NULL CHECK (jsonb_typeof(layout) = 'object'),
    layout_sha256 CHAR(64) NOT NULL CHECK (layout_sha256 ~ '^[0-9a-f]{64}$'),
    status VARCHAR(12) NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','approved')),
    created_by UUID REFERENCES users(id),
    approved_by UUID REFERENCES users(id),
    approved_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (template_code, version),
    CHECK ((status = 'draft' AND approved_by IS NULL AND approved_at IS NULL)
        OR (status = 'approved' AND approved_by IS NOT NULL AND approved_at IS NOT NULL))
);
ALTER TABLE exams ADD COLUMN answer_sheet_template_id UUID REFERENCES answer_sheet_templates(id) ON DELETE RESTRICT;
ALTER TABLE answer_sheets ADD COLUMN template_id UUID REFERENCES answer_sheet_templates(id) ON DELETE RESTRICT;
CREATE INDEX idx_answer_sheet_templates_status ON answer_sheet_templates(status, template_code, version DESC);
CREATE INDEX idx_exams_answer_sheet_template ON exams(answer_sheet_template_id);
CREATE INDEX idx_answer_sheets_template ON answer_sheets(template_id);
CREATE FUNCTION prevent_approved_answer_sheet_template_mutation()
RETURNS TRIGGER AS $$
BEGIN
    IF OLD.status = 'approved' THEN
        RAISE EXCEPTION 'Approved answer-sheet templates are immutable; create a new version instead';
    END IF;
    IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER trg_immutable_approved_answer_sheet_template
BEFORE UPDATE OR DELETE ON answer_sheet_templates
FOR EACH ROW EXECUTE FUNCTION prevent_approved_answer_sheet_template_mutation();
