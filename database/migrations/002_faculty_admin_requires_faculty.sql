DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM users
        WHERE role = 'faculty_admin' AND faculty_id IS NULL
    ) THEN
        RAISE EXCEPTION
            'Cannot apply faculty-admin scope constraint: an existing faculty_admin has no faculty';
    END IF;
END
$$;

ALTER TABLE users
    ADD CONSTRAINT users_faculty_admin_requires_faculty
    CHECK (role <> 'faculty_admin' OR faculty_id IS NOT NULL)
    NOT VALID;

ALTER TABLE users
    VALIDATE CONSTRAINT users_faculty_admin_requires_faculty;
