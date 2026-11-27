from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.database import initialize_db
from app.routers import analytics, auth, ledger, voice


@asynccontextmanager
async def lifespan(_app: FastAPI):
    initialize_db()
    yield


app = FastAPI(title="BolPe API", version="1.0.0", lifespan=lifespan)
app.include_router(auth.router)
app.include_router(ledger.router)
app.include_router(analytics.router)
app.include_router(voice.router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


static_dir = Path(__file__).parent / "static"
if static_dir.is_dir():
    app.mount("/", StaticFiles(directory=static_dir, html=True), name="frontend")
