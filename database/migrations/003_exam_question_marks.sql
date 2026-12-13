CREATE TABLE IF NOT EXISTS exam_question_marks (
    exam_id UUID NOT NULL REFERENCES exams(id) ON DELETE CASCADE,
    question_number INTEGER NOT NULL CHECK (question_number > 0),
    marks NUMERIC(7,2) NOT NULL CHECK (marks > 0),
    PRIMARY KEY (exam_id, question_number)
);
