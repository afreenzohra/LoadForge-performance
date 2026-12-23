"""LoadForge FastAPI application."""
import logging
from contextlib import asynccontextmanager

import hmac

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import router
from app.core.config import get_settings
from app.core.logging import register_secret, setup_logging
from app.database.db import init_db
from app.services.test_service import recover_stale_runs


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    setup_logging(s.log_level)
    register_secret(s.llm_api_key)
    init_db()
    n = recover_stale_runs()
    if n:
        logging.getLogger("loadforge").warning("marked %d interrupted run(s) as failed", n)
    yield


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="LoadForge", version="1.0.0", description="Universal performance testing platform powered by Grafana k6",
                  lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_list, allow_methods=["GET", "POST", "DELETE"],
                       allow_headers=["Content-Type", "X-LoadForge-Token"])
    if s.access_token:
        register_secret(s.access_token)

        @app.middleware("http")
        async def require_token(request: Request, call_next):
            path = request.url.path
            if path.startswith("/api") and path != "/api/health" and request.method != "OPTIONS":
                sent = request.headers.get("x-loadforge-token", "")
                if not hmac.compare_digest(sent.encode(), s.access_token.encode()):
                    return JSONResponse({"detail": "Access token required"}, status_code=401)
            return await call_next(request)
    app.include_router(router)
    dist = s.frontend_dist
    if dist.exists():  # production build served by the API (Docker)
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            f = (dist / path).resolve()
            if path and f.is_file() and dist.resolve() in f.parents:
                return FileResponse(f)
            return FileResponse(dist / "index.html")
    return app


app = create_app()
