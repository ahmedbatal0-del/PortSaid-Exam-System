from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from .auth import (
    get_db,
    verify_password,
    hash_password,
    create_access_token,
    get_current_user,
)

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])

# Perform the same expensive password-hash verification when the account is
# missing or inactive, reducing username/account-state timing differences.
DUMMY_PASSWORD_HASH = hash_password("nonexistent-account-password-verification")


@router.post("/token")
def login(form: OAuth2PasswordRequestForm = Depends()):
    try:
        with get_db() as conn, conn.cursor() as cur:
            cur.execute(
                """SELECT username, password_hash, role, faculty_id, is_active
                   FROM users WHERE username = %s""",
                (form.username,),
            )
            user = cur.fetchone()
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Authentication service unavailable") from exc

    stored_hash = (
        user["password_hash"]
        if user and user["is_active"]
        else DUMMY_PASSWORD_HASH
    )
    password_valid = verify_password(form.password, stored_hash)

    if not user or not user["is_active"] or not password_valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = create_access_token(
        user["username"], user["role"],
        str(user["faculty_id"]) if user["faculty_id"] else None
    )
    return {"access_token": token, "token_type": "bearer"}


@router.get("/me")
def current_user(user=Depends(get_current_user)):
    return {
        "username": user["username"],
        "full_name": user["full_name"],
        "role": user["role"],
        "faculty_id": str(user["faculty_id"]) if user["faculty_id"] else None,
    }
