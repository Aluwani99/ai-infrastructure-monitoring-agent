import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import Settings
from app.monitor import Monitor

logging.basicConfig(level=logging.INFO)
settings = Settings.from_env()
monitor = Monitor(settings)


async def polling_loop() -> None:
    while True:
        try:
            await monitor.collect()
        except Exception:
            logging.exception("Monitoring collection failed")
        await asyncio.sleep(settings.poll_interval)


@asynccontextmanager
async def lifespan(_: FastAPI):
    task = asyncio.create_task(polling_loop())
    yield
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
    await monitor.close()


app = FastAPI(title="Infrastructure Sentinel", lifespan=lifespan)
app.mount("/static", StaticFiles(directory="app/static"), name="static")


@app.get("/")
async def dashboard():
    return FileResponse("app/static/index.html")


@app.get("/api/status")
async def status():
    return {
        "metrics": monitor.metrics,
        "targets": monitor.targets,
        "events": monitor.events,
        "event_log_status": monitor.event_log_status,
        "alerts": list(monitor.alerts),
        "history": list(monitor.history),
        "poll_interval": settings.poll_interval,
        "ai_enabled": bool(settings.openai_api_key),
    }


@app.get("/health")
async def health():
    return {"status": "ok"}
