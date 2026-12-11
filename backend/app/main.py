from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic_settings import BaseSettings, SettingsConfigDict
import psycopg


class Settings(BaseSettings):
    app_name: str = "Port Said University Exam System API"
    app_version: str = "0.3.0"
    database_url: str = "postgresql://exam_user:change_me@db:5432/exam_system"
    cors_origins: str = "http://localhost:5173"
    jwt_secret_key: str = "development-only-change-this-secret-before-any-deployment"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.settings = settings
    yield


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Development API. Security controls are in progress; not approved for production.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[x.strip() for x in settings.cors_origins.split(",") if x.strip()],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.get("/", tags=["System"])
def root():
    return {"service": settings.app_name, "version": settings.app_version, "status": "running"}


@app.get("/api/v1/health", tags=["System"])
def health():
    return {"status": "ok", "api": "available"}


@app.get("/api/v1/health/database", tags=["System"])
def database_health():
    try:
        with psycopg.connect(settings.database_url, connect_timeout=3) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
        return {"status": "ok", "database": "connected"}
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database unavailable") from exc


@app.get("/api/v1/system/info", tags=["System"])
def system_info():
    return {
        "name": settings.app_name,
        "version": settings.app_version,
        "environment": "development",
        "production_ready": False,
        "notice": "Do not use real student records until independent security review and production hardening are complete.",
    }


from .auth_routes import router as auth_router
from .routes import router as academic_router

app.include_router(auth_router)
app.include_router(academic_router)
