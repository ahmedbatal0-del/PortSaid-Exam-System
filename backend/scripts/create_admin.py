"""Create the first system administrator from environment variables.

Run inside the backend container after setting BOOTSTRAP_ADMIN_USERNAME,
BOOTSTRAP_ADMIN_PASSWORD and BOOTSTRAP_ADMIN_NAME. Do not commit credentials.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app.main  # Load settings and API modules before importing auth to avoid circular initialization.
from app.auth import get_db, hash_password

username = os.environ.get("BOOTSTRAP_ADMIN_USERNAME", "").strip()
password = os.environ.get("BOOTSTRAP_ADMIN_PASSWORD", "")
full_name = os.environ.get("BOOTSTRAP_ADMIN_NAME", "").strip()

if not username or not full_name or len(password) < 14:
    raise SystemExit("Set username, full name and a password of at least 14 characters.")

with get_db() as conn, conn.cursor() as cur:
    cur.execute("SELECT id FROM users WHERE username = %s", (username,))
    if cur.fetchone():
        raise SystemExit("This username already exists; no changes made.")
    cur.execute(
        """INSERT INTO users (username, password_hash, full_name, role, faculty_id)
           VALUES (%s, %s, %s, 'super_admin', NULL)""",
        (username, hash_password(password), full_name),
    )

print("Initial administrator created. Remove bootstrap credentials from the environment.")
