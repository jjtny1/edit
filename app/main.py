"""FastAPI application entrypoint (WS-9).

Wires up CORS (restricted to localhost origins per the frozen REST contract),
initializes the SQLite database on startup, mounts the REST router, and serves
the static frontend from ``web/`` (populated by WS-10).
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.routes import router
from app.config import settings
from app.db.models import init_db

# Repository root: this file lives at <repo>/app/main.py
_REPO_ROOT = Path(__file__).resolve().parent.parent
_WEB_DIR = _REPO_ROOT / "web"

# Matches http://localhost and http://127.0.0.1 on any port (or no port).
_LOCALHOST_ORIGIN_REGEX = r"^http://(localhost|127\.0\.0\.1)(:\d+)?$"


@asynccontextmanager
async def _lifespan(app: FastAPI):
    """Create the database file and schema on startup."""
    init_db(settings.db_path)
    yield


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    app = FastAPI(title="Beat-Synced Video Editor", lifespan=_lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=_LOCALHOST_ORIGIN_REGEX,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # REST endpoints first so they take precedence over the static mount at /.
    app.include_router(router)

    # Static frontend (WS-10). The directory may be empty for now.
    _WEB_DIR.mkdir(parents=True, exist_ok=True)
    app.mount("/", StaticFiles(directory=str(_WEB_DIR), html=True), name="web")

    return app


app = create_app()
