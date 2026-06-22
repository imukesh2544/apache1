"""
StratEdge Pro - Main FastAPI Application
"""
import os
import time
import structlog
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.database import engine, Base
from app.api.routes import (
    auth, strategies, backtests, data, reports, websocket, health
)

log = structlog.get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup / shutdown lifecycle."""
    log.info("StratEdge Pro starting", version="1.0.0", env=settings.ENVIRONMENT)

    # Create data directories
    for d in [settings.DATA_DIR, settings.PARQUET_DIR, settings.REPORTS_DIR]:
        os.makedirs(d, exist_ok=True)

    yield

    log.info("StratEdge Pro shutting down")


app = FastAPI(
    title="StratEdge Pro",
    description="Institutional-Grade Trading Strategy Research & Backtesting Platform",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url="/api/redoc",
)

# ─── Middleware ────────────────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1000)


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.time()
    response = await call_next(request)
    duration = round(time.time() - start, 3)
    log.info("request", method=request.method, path=request.url.path,
             status=response.status_code, duration=duration)
    return response


# ─── Routes ───────────────────────────────────────────────────────────────────
app.include_router(health.router, tags=["Health"])
app.include_router(auth.router, prefix="/api/auth", tags=["Auth"])
app.include_router(strategies.router, prefix="/api/strategies", tags=["Strategies"])
app.include_router(backtests.router, prefix="/api/backtests", tags=["Backtests"])
app.include_router(data.router, prefix="/api/data", tags=["Market Data"])
app.include_router(reports.router, prefix="/api/reports", tags=["Reports"])
app.include_router(websocket.router, prefix="/ws", tags=["WebSocket"])


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    log.error("unhandled_error", path=request.url.path, error=str(exc))
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})
