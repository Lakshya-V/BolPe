from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import voice_pipeline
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
    live = voice_pipeline.live_voice_enabled()
    return {"status": "ok", "voice_mode": "live" if live else "demo", "mock_mode": not live}


if STATIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="frontend")
