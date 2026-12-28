"""
main.py
────────────────────────────────────────────────────────────────────────────────
FastAPI Application Entry Point
────────────────────────────────────────────────────────────────────────────────

WHAT THIS DOES:
    Creates the FastAPI application, registers all routers, configures
    middleware (CORS, rate limiting, logging), connects to the database
    and Redis on startup, and exposes health check endpoints.

    This is the file uvicorn runs:
        uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

    Startup sequence:
        1. Validate settings (raises on missing required env vars)
        2. Configure logging
        3. Initialise Sentry (if DSN set)
        4. Connect to database, run health check
        5. Connect to Redis
        6. Register all API routers
        7. Register WebSocket endpoint for dashboard
        8. Start the bot loop in a background task

    Shutdown sequence:
        1. Signal bot loop to stop gracefully
        2. Close all Deriv WebSocket subscriptions
        3. Close database engine / Redis connection pool
────────────────────────────────────────────────────────────────────────────────
"""

from __future__ import annotations
import asyncio
import gzip
import logging
import logging.config
import os
import time
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.config import settings
from app.database.session import check_connection, create_tables, get_session

logger = logging.getLogger(__name__)
RUNNING_ON_VERCEL = (
    os.getenv("VERCEL") == "1"
    or os.getenv("VERCEL_ENV") is not None
    or os.getenv("VERCEL_SERVERLESS") == "1"
)


# ── Logging Setup ─────────────────────────────────────────────────────────────

def configure_logging() -> None:
    """Configure structured logging for the entire application."""
    logging.config.dictConfig({
        "version":    1,
        "disable_existing_loggers": False,
        "formatters": {
            "standard": {
                "format": "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                "datefmt": "%Y-%m-%d %H:%M:%S",
            },
            "json": {
                "()":     "pythonjsonlogger.jsonlogger.JsonFormatter",
                "format": "%(asctime)s %(levelname)s %(name)s %(message)s",
            },
        },
        "handlers": {
            "console": {
                "class":     "logging.StreamHandler",
                "formatter": "json" if settings.is_production else "standard",
                "level":     settings.LOG_LEVEL,
            },
        },
        "root": {
            "level":    settings.LOG_LEVEL,
            "handlers": ["console"],
        },
        "loggers": {
            "uvicorn":       {"level": "INFO",    "propagate": False, "handlers": ["console"]},
            "sqlalchemy":    {"level": "WARNING", "propagate": False, "handlers": ["console"]},
            "websockets":    {"level": "WARNING", "propagate": False, "handlers": ["console"]},
            "httpx":         {"level": "WARNING", "propagate": False, "handlers": ["console"]},
        },
    })


# ── Lifespan ──────────────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator:
    """
    FastAPI lifespan context manager.
    Replaces the deprecated @app.on_event("startup") / ("shutdown") pattern.
    Everything before `yield` runs on startup, everything after on shutdown.
    """
    # ── STARTUP ───────────────────────────────────────────────────────────────
    configure_logging()
    logger.info("=" * 60)
    logger.info("Starting %s v%s [%s]",
                settings.APP_NAME, settings.APP_VERSION, settings.ENVIRONMENT)
    logger.info("=" * 60)

    # Sentry error tracking
    if settings.sentry_enabled:
        try:
            import sentry_sdk
            sentry_sdk.init(dsn=settings.SENTRY_DSN, traces_sample_rate=0.1)
            logger.info("Sentry initialised")
        except ImportError:
            logger.warning("sentry-sdk not installed — error tracking disabled")

    # Database
    logger.info("Connecting to database...")
    db_ok = await check_connection()
    if not db_ok:
        logger.error("Database connection FAILED — check DATABASE_URL in .env")
    elif not RUNNING_ON_VERCEL or settings.is_production:
        await create_tables()
        logger.info("Database connected ✓")
    else:
        logger.info("Database connected ✓ (schema managed externally on Vercel)")

    # Redis
    try:
        import redis.asyncio as aioredis
        app.state.redis = aioredis.from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True,
        )
        await app.state.redis.ping()
        logger.info("Redis connected ✓")
    except Exception as exc:
        logger.warning("Redis not available: %s — running without cache", exc)
        app.state.redis = None

    logger.info("API ready — listening on port 8000")
    logger.info("-" * 60)

    news_sync_task = None
    if os.getenv("NEWS_AUTO_SYNC", "true").lower() not in {"0", "false", "no"} and db_ok:
        async def _news_sync_loop():
            from app.api.routes.news import sync_forex_factory_feed
            while True:
                try:
                    async with get_session() as db:
                        await sync_forex_factory_feed(db)
                except Exception as exc:
                    logger.warning("Automatic Forex Factory sync failed: %s", exc)
                await asyncio.sleep(int(os.getenv("NEWS_SYNC_INTERVAL_SECONDS", "900")))
        news_sync_task = asyncio.create_task(_news_sync_loop())

    yield   # ← App is running here

    # ── SHUTDOWN ──────────────────────────────────────────────────────────────
    logger.info("Shutting down %s...", settings.APP_NAME)
    if news_sync_task:
        news_sync_task.cancel()
        try:
            await news_sync_task
        except asyncio.CancelledError:
            pass
    if hasattr(app.state, "scanner"):
        await asyncio.to_thread(app.state.scanner.stop)
    if hasattr(app.state, "mt5_demo"):
        await asyncio.to_thread(app.state.mt5_demo.stop)
    if hasattr(app.state, "redis") and app.state.redis:
        await app.state.redis.aclose()
        logger.info("Redis connection closed")
    logger.info("Shutdown complete")


# ── App Creation ──────────────────────────────────────────────────────────────

def create_app() -> FastAPI:
    """
    Factory function that creates and configures the FastAPI application.
    Allows easy creation of test instances with different configs.
    """
    app = FastAPI(
        title        = settings.APP_NAME,
        version      = settings.APP_VERSION,
        description  = "Mean Reversion Trading Bot — REST API",
        docs_url     = "/docs"  if not settings.is_production else None,
        redoc_url    = "/redoc" if not settings.is_production else None,
        lifespan     = lifespan,
    )

    # ── Middleware ────────────────────────────────────────────────────────────

    # Request timing middleware
    from app.api.security import protect_api
    app.middleware("http")(protect_api)

    @app.get("/api/auth/me")
    async def whoami(request: Request):
        return {"role": request.state.role, "demo": settings.DERIV_DEMO,
                "account_id": settings.DERIV_ACCOUNT_ID}

    @app.middleware("http")
    async def add_timing_header(request: Request, call_next):
        start = time.perf_counter()
        response = await call_next(request)
        ms = (time.perf_counter() - start) * 1000
        response.headers["X-Process-Time-Ms"] = f"{ms:.1f}"
        return response

    # ── Routers ───────────────────────────────────────────────────────────────
    # Import here to avoid circular imports at module level
    from app.api.routes import bot_control, config, risk, signals, test, trades, news, strategies, paper_trades, users
    from app.auth.router import router as auth_router

    app.include_router(auth_router,        prefix="/api/auth",     tags=["Authentication"])
    app.include_router(users.router,       prefix="/api/users",    tags=["Users"])
    app.include_router(trades.router,      prefix="/api/trades",   tags=["Trades"])
    app.include_router(signals.router,     prefix="/api/signals",  tags=["Signals"])
    app.include_router(paper_trades.router, prefix="/api/paper-trades", tags=["Paper Trading"])
    app.include_router(risk.router,        prefix="/api/risk",     tags=["Risk"])
    app.include_router(bot_control.router, prefix="/api/bot",      tags=["Bot Control"])
    app.include_router(config.router,      prefix="/api/config",   tags=["Config"])
    app.include_router(test.router,        prefix="/api",          tags=["Diagnostics"])
    from app.api.routes import scanner
    app.include_router(scanner.router, prefix="/api/scanner", tags=["Forward Scanner"])
    from app.api.routes import backtest, analysis, optimization
    app.include_router(analysis.router, prefix="/api/analysis", tags=["Automated Research"])
    app.include_router(optimization.router, prefix="/api/optimization", tags=["Strategy Optimization"])
    from app.api.routes import metrics
    app.include_router(metrics.router, prefix="/api", tags=["Monitoring"])

    app.include_router(backtest.router, prefix="/api/backtest", tags=["Backtest"])
    from app.api.routes import institutional
    app.include_router(institutional.router, prefix="/api/institutional", tags=["Institutional Research"])
    from app.api.routes import research_registry
    app.include_router(research_registry.router, prefix="/api/research-registry", tags=["Research Registry"])
    from app.api.routes import instrument_catalog
    app.include_router(instrument_catalog.router, prefix="/api/instruments", tags=["Instrument Catalog"])
    from app.api.routes import csv_data
    app.include_router(csv_data.router, prefix="/api/csv-data", tags=["CSV Data"])
    from app.api.routes import orb_research
    app.include_router(orb_research.router, prefix="/api/orb-research", tags=["ORB Experiments Lab"])
    from app.api.routes import research_lab, master_rerun
    app.include_router(research_lab.router, prefix="/api/research-lab", tags=["Research Lab"])
    app.include_router(master_rerun.router, prefix="/api/research-lab", tags=["Research Lab"])
    app.include_router(news.router, prefix="/api/news", tags=["News"])
    app.include_router(strategies.router, prefix="/api/strategies", tags=["Strategies"])
    from app.cross_asset_macro.api.routes import router as macro_router
    app.include_router(macro_router, prefix="/api/macro", tags=["Macro Research"])
    from app.cross_asset_macro.api.exp005_routes import router as exp005_router
    app.include_router(exp005_router, prefix="/api/macro/exp005", tags=["Experiment 005"])
    if os.name == "nt" and not RUNNING_ON_VERCEL:
        from app.api.routes import mt5
        app.include_router(mt5.router, prefix="/api/mt5", tags=["MT5 Demo"])

    # ── Health & Meta Endpoints ───────────────────────────────────────────────

    @app.get("/health", tags=["Meta"])
    async def health_check(request: Request):
        """
        Health check endpoint.
        Returns 200 if the API is running.
        Used by Docker health checks and load balancers.
        """
        redis_ok = False
        if hasattr(request.app.state, "redis") and request.app.state.redis:
            try:
                await request.app.state.redis.ping()
                redis_ok = True
            except Exception:
                pass

        db_ok = await check_connection()

        # Redis is an optional cache. Vercel/Supabase deployments can run without it.
        status = "healthy" if db_ok else "degraded"
        return JSONResponse(
            status_code = 200 if status == "healthy" else 503,
            content     = {
                "status":      status,
                "version":     settings.APP_VERSION,
                "analysis_schema_version": 2,
                "environment": settings.ENVIRONMENT,
                "database":    "ok" if db_ok else "error",
                "redis":       "ok" if redis_ok else "unavailable",
            },
        )

    @app.get("/", tags=["Meta"])
    async def root():
        return {
            "name":    settings.APP_NAME,
            "version": settings.APP_VERSION,
            "docs":    "/docs",
            "health":  "/health",
        }

    # ── Global Exception Handlers ─────────────────────────────────────────────

    @app.exception_handler(ValueError)
    async def value_error_handler(request: Request, exc: ValueError):
        logger.warning("ValueError on %s: %s", request.url, exc)
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    @app.exception_handler(Exception)
    async def generic_exception_handler(request: Request, exc: Exception):
        logger.error("Unhandled exception on %s: %s", request.url, exc, exc_info=True)
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error"},
        )

    # Outermost middleware also adds CORS headers to authentication failures.
    # Inner transport concern first: decode gzip-encoded request bodies (large
    # CSV uploads are gzipped by the frontend via CompressionStream).
    app.add_middleware(_GzipRequestBodyMiddleware)
    app.add_middleware(CORSMiddleware, allow_origins=settings.ALLOWED_ORIGINS,
                       allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
                       allow_headers=["Authorization", "Content-Type", "Content-Encoding"])
    return app


class _GzipRequestBodyMiddleware:
    """Pure-ASGI middleware that transparently decompresses gzip-encoded
    request bodies (Content-Encoding: gzip). No-ops for every other request."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and dict(scope.get("headers") or {}).get(
                b"content-encoding", b"").lower().strip() in (b"gzip", b"x-gzip"):
            chunks: list[bytes] = []
            while True:
                message = await receive()
                if message["type"] == "http.request":
                    chunks.append(message.get("body", b""))
                    if not message.get("more_body"):
                        break
                elif message["type"] == "http.disconnect":
                    return
            body = gzip.decompress(b"".join(chunks))
            sent = {"done": False}

            async def replay():
                if not sent["done"]:
                    sent["done"] = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return {"type": "http.disconnect"}

            await self.app(scope, replay, send)
        else:
            await self.app(scope, receive, send)


# ── Module-level app instance (for uvicorn) ───────────────────────────────────
app = create_app()
