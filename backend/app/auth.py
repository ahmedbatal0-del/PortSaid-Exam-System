from datetime import datetime, timedelta, timezone
from typing import Annotated

import jwt
import psycopg
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from psycopg.rows import dict_row
from pwdlib import PasswordHash

from .config import settings

password_hash = PasswordHash.recommended()
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/token")


def get_db():
    return psycopg.connect(settings.database_url, row_factory=dict_row)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return password_hash.verify(plain_password, hashed_password)
    except Exception:
        return False


def hash_password(plain_password: str) -> str:
    return password_hash.hash(plain_password)


def create_access_token(subject: str, role: str, faculty_id: str | None) -> str:
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=settings.access_token_expire_minutes)
    payload = {
        "sub": subject,
        "role": role,
        "faculty_id": faculty_id,
        "exp": expires,
        "iat": now,
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def get_current_user(token: Annotated[str, Depends(oauth2_scheme)]):
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired authentication token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
        username = payload.get("sub")
        if not username:
            raise unauthorized
    except jwt.PyJWTError:
        raise unauthorized

    try:
        with get_db() as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT id, username, full_name, role, faculty_id, is_active
                   FROM users WHERE username = %s""",
                (username,),
            )
            user = cur.fetchone()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Authentication service unavailable") from exc

    if not user or not user["is_active"]:
        raise unauthorized
    return user


def require_roles(*roles: str):
    def checker(user=Depends(get_current_user)):
        if user["role"] not in roles:
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return user
    return checker


def enforce_faculty_scope(user: dict, faculty_id):
    if user["role"] not in ("super_admin", "university_admin") and str(user["faculty_id"]) != str(faculty_id):
        raise HTTPException(status_code=403, detail="Access to this faculty is not permitted")
