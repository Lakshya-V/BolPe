from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import config, voice_pipeline
from app.database import initialize_db
from app.routers import analytics, customers, ledger, settings, voice

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"  # backend/static (Vite build output)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    initialize_db()
    yield


app = FastAPI(title="BolPe API", version="1.0.0", lifespan=lifespan)
app.include_router(voice.router)
app.include_router(ledger.router)
app.include_router(customers.router)
app.include_router(analytics.router)
app.include_router(settings.router)


@app.get("/api/health")
def health() -> dict:
    configured = voice_pipeline.live_voice_enabled()
    active = voice_pipeline.live_voice_active()
    # voice_mode drives how the app listens; mock_mode only says whether live voice is configured.
    status = {"status": "ok", "voice_mode": "live" if active else "demo", "mock_mode": not configured}
    if configured and not active:
        status["live_limit_reached"] = True
    if config.DEFAULT_UI_LANGUAGE != "hinglish":  # only when a deployment sets one
        status["default_ui_language"] = config.DEFAULT_UI_LANGUAGE
    return status


# ---------------------------------------------------------------- frontend files
# Order matters: real files are routed explicitly first; the SPA fallback is registered last
# and never answers for a missing file, so a broken asset is a 404 instead of index.html.

for _folder in ("assets", "icons"):
    if (STATIC_DIR / _folder).is_dir():
        app.mount(f"/{_folder}", StaticFiles(directory=STATIC_DIR / _folder), name=_folder)


def _static_file(name: str, media_type: str, cache: str = "no-cache") -> FileResponse:
    path = STATIC_DIR / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": cache})


@app.api_route("/manifest.json", methods=["GET", "HEAD"], include_in_schema=False)
def manifest() -> FileResponse:
    return _static_file("manifest.json", "application/manifest+json")


@app.api_route("/sw.js", methods=["GET", "HEAD"], include_in_schema=False)
def service_worker() -> FileResponse:
    return _static_file("sw.js", "text/javascript")


@app.api_route("/icon.svg", methods=["GET", "HEAD"], include_in_schema=False)
def icon_svg() -> FileResponse:
    return _static_file("icon.svg", "image/svg+xml")


@app.api_route("/icon-maskable.svg", methods=["GET", "HEAD"], include_in_schema=False)
def icon_maskable_svg() -> FileResponse:
    return _static_file("icon-maskable.svg", "image/svg+xml")


_RESERVED_PREFIXES = {"api", "assets", "icons"}


@app.api_route("/{full_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
def spa_fallback(full_path: str) -> FileResponse:
    parts = full_path.split("/")
    if parts[0] in _RESERVED_PREFIXES or "." in parts[-1]:
        raise HTTPException(status_code=404, detail="Not found")
    return _static_file("index.html", "text/html")
