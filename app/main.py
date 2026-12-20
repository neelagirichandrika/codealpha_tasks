"""FastAPI entrypoint for the Data Redundancy Removal System."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.database import check_db_connection, get_db, init_db
from app.routers import audit, records, reviews
from app.services.audit_service import log_event

logger = logging.getLogger(__name__)
FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"


@asynccontextmanager
async def lifespan(_: FastAPI):
    """Run startup tasks once when the server boots."""
    try:
        init_db()
        logger.info("Database tables verified successfully.")
    except SQLAlchemyError as exc:
        logger.warning(
            "Could not initialize database on startup (%s). "
            "Make sure PostgreSQL is running.",
            exc,
        )
    yield


app = FastAPI(
    title=settings.app_name,
    description=(
        "Validates incoming records, prevents exact and near-duplicate insertion, "
        "handles possible false positives via a review queue, and maintains a full audit log."
    ),
    version="0.4.0",
    lifespan=lifespan,
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """Log invalid record submissions to audit_logs and return a clean 422 response."""
    errors = jsonable_encoder(exc.errors())

    if request.method == "POST" and request.url.path.rstrip("/") == "/records":
        raw_body = exc.body
        snapshot = raw_body if isinstance(raw_body, dict) else {"raw_body": str(raw_body)}
        summary = "; ".join(
            f"{'.'.join(str(part) for part in err.get('loc', []) if part != 'body')}: {err.get('msg', 'invalid')}"
            for err in errors
        )

        # Use FastAPI's dependency override mechanism so tests using an override DB work seamlessly.
        db_provider = app.dependency_overrides.get(get_db, get_db)
        db_gen = db_provider()
        try:
            db = next(db_gen)
            log_event(
                db,
                event_type="REJECTED_INVALID",
                reason_code="VALIDATION_ERROR",
                payload_snapshot=jsonable_encoder(snapshot),
                details=summary or "Incoming record failed schema validation.",
                commit=True,
            )
        except Exception as log_exc:  # Never hide the 422 error if audit DB write fails.
            logger.warning("Could not write REJECTED_INVALID audit log: %s", log_exc)
        finally:
            try:
                next(db_gen)
            except StopIteration:
                pass

    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={
            "status": "REJECTED_INVALID",
            "reason_code": "VALIDATION_ERROR",
            "message": "Record failed validation before duplicate detection.",
            "errors": errors,
        },
    )


app.include_router(records.router)
app.include_router(reviews.router)
app.include_router(audit.router)

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/", include_in_schema=False)
def serve_dashboard():
    """Serve the HTML/CSS/JS dashboard directly from FastAPI."""
    index_file = FRONTEND_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return JSONResponse({"app": settings.app_name, "status": "running", "docs": "/docs"})


@app.get("/api/info", tags=["System"])
def api_info() -> dict:
    """Basic API metadata endpoint."""
    return {
        "app": settings.app_name,
        "environment": settings.app_env,
        "status": "running",
        "docs": "/docs",
        "health": "/health",
    }


@app.get("/health", tags=["System"])
def health_check() -> JSONResponse:
    """Verify both the API server and PostgreSQL database connectivity."""
    try:
        check_db_connection()
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content={
                "status": "healthy",
                "database": "connected",
                "environment": settings.app_env,
            },
        )
    except SQLAlchemyError as exc:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "unhealthy",
                "database": "disconnected",
                "detail": str(exc.__class__.__name__),
            },
        )
