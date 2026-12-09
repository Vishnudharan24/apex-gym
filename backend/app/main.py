import os
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from .api import router as api_router
from .auth import router as auth_router
from .database import SessionLocal


def create_app() -> FastAPI:
    application = FastAPI(title="Apex Gym API", version="0.1.0")
    configured_origins = os.getenv("CORS_ORIGINS") or os.getenv("ALLOWED_ORIGINS", "http://localhost:5173")
    origins = [origin.strip().rstrip("/") for origin in configured_origins.split(",") if origin.strip()]
    application.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Request-ID"],
    )

    @application.middleware("http")
    async def request_id_middleware(request: Request, call_next):
        request.state.request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        return response

    @application.exception_handler(HTTPException)
    async def http_problem(request: Request, exc: HTTPException):
        titles = {400: "Bad Request", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found", 409: "Conflict", 422: "Unprocessable Entity", 429: "Too Many Requests", 503: "Service Unavailable"}
        codes = {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found", 409: "conflict", 422: "unprocessable_entity", 429: "rate_limited", 503: "service_unavailable"}
        detail = exc.detail if isinstance(exc.detail, str) else "Request failed"
        content = {
            "type": "about:blank",
            "title": titles.get(exc.status_code, "Request Failed"),
            "status": exc.status_code,
            "detail": detail,
            "code": exc.headers.get("X-Error-Code", codes.get(exc.status_code, "request_failed")) if exc.headers else codes.get(exc.status_code, "request_failed"),
            "request_id": getattr(request.state, "request_id", str(uuid.uuid4())),
        }
        return JSONResponse(content, status_code=exc.status_code, media_type="application/problem+json", headers=exc.headers)

    @application.exception_handler(RequestValidationError)
    async def validation_problem(request: Request, exc: RequestValidationError):
        errors = [{"field": ".".join(str(item) for item in error["loc"]), "message": error["msg"]} for error in exc.errors()]
        return JSONResponse({
            "type": "about:blank", "title": "Bad Request", "status": 400,
            "detail": "Request validation failed", "code": "validation_error",
            "errors": errors, "request_id": getattr(request.state, "request_id", str(uuid.uuid4())),
        }, status_code=400, media_type="application/problem+json")

    @application.exception_handler(Exception)
    async def unexpected_problem(request: Request, exc: Exception):
        return JSONResponse({
            "type": "about:blank", "title": "Internal Server Error", "status": 500,
            "detail": "An unexpected error occurred", "code": "internal_error",
            "request_id": getattr(request.state, "request_id", str(uuid.uuid4())),
        }, status_code=500, media_type="application/problem+json")

    application.include_router(auth_router)
    application.include_router(api_router)

    @application.get("/health/live", tags=["health"])
    def live():
        return {"status": "ok"}

    @application.get("/health/ready", tags=["health"])
    def ready():
        try:
            with SessionLocal() as db:
                db.execute(text("SELECT 1"))
        except SQLAlchemyError:
            return JSONResponse({"status": "not_ready"}, status_code=503)
        return {"status": "ready"}

    return application


app = create_app()
