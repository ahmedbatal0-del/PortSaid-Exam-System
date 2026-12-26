from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import psycopg

from .config import settings
from .upload_limits import UploadBodyLimitMiddleware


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

app.add_middleware(UploadBodyLimitMiddleware)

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
from .results_routes import router as results_router
from .barcode_routes import router as barcode_router

app.include_router(auth_router)
app.include_router(academic_router)
app.include_router(results_router)
app.include_router(barcode_router)
