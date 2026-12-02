import asyncio
import hmac
import logging
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.config import Settings
from app.monitor import Monitor

logging.basicConfig(level=logging.INFO)
settings = Settings.from_env()
monitor = Monitor(settings)
remote_agents: dict[str, dict[str, Any]] = {}
remote_alerts: dict[str, dict[str, Any]] = {}
MAX_REMOTE_ALERTS = 1000


class AgentReport(BaseModel):
    agent_id: str = Field(min_length=1, max_length=128)
    hostname: str = Field(min_length=1, max_length=255)
    metrics: dict[str, Any]
    targets: list[dict[str, Any]] = Field(default_factory=list, max_length=100)
    events: list[dict[str, Any]] = Field(default_factory=list, max_length=20)
    event_log_status: str = Field(max_length=32)
    alerts: list[dict[str, Any]] = Field(default_factory=list, max_length=100)


def verify_agent_token(authorization: str | None, expected: str | None) -> None:
    if not expected:
        raise HTTPException(status_code=503, detail="Agent ingestion is not configured")
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Bearer token required")
    supplied = authorization.removeprefix("Bearer ")
    if not hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8")):
        raise HTTPException(status_code=401, detail="Invalid agent token")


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
    now = datetime.now(timezone.utc)
    stale_after = max(settings.poll_interval * 3, 90)
    agents = []
    if monitor.metrics:
        local_last_seen = datetime.fromisoformat(monitor.metrics["timestamp"])
        agents.append({
            "agent_id": "local",
            "hostname": monitor.metrics["hostname"],
            "status": "online" if (now - local_last_seen).total_seconds() <= stale_after else "offline",
            "last_seen": monitor.metrics["timestamp"],
            "event_log_status": monitor.event_log_status,
            "metrics": monitor.metrics,
        })

    targets = list(monitor.targets)
    events = list(monitor.events)
    for agent_id, report in remote_agents.items():
        last_seen = datetime.fromisoformat(report["received_at"])
        online = (now - last_seen).total_seconds() <= stale_after
        hostname = report["hostname"]
        agents.append({
            "agent_id": agent_id,
            "hostname": hostname,
            "status": "online" if online else "offline",
            "last_seen": report["received_at"],
            "event_log_status": report["event_log_status"],
            "metrics": report["metrics"],
        })
        targets.extend({
            **target,
            "agent_id": agent_id,
            "id": f"{agent_id}:{target.get('id', '')}",
            "name": f"{hostname} · {target.get('name', 'Target')}",
            "healthy": target.get("healthy", False) and online,
            "detail": target.get("detail", "") if online else "Agent has stopped reporting",
        } for target in report["targets"])
        events.extend({
            **event, "agent_id": agent_id, "hostname": hostname,
        } for event in report["events"])

    alerts = list(monitor.alerts) + list(remote_alerts.values())
    alerts.sort(key=lambda alert: alert.get("created_at", ""), reverse=True)
    return {
        "metrics": monitor.metrics,
        "targets": targets,
        "events": events,
        "event_log_status": monitor.event_log_status,
        "alerts": alerts[:100],
        "history": list(monitor.history),
        "agents": agents,
        "poll_interval": settings.poll_interval,
        "ai_enabled": bool(settings.openai_api_key),
    }


@app.post("/api/agents/report")
async def receive_agent_report(
    report: AgentReport,
    authorization: str | None = Header(default=None),
):
    verify_agent_token(authorization, settings.agent_ingest_token)

    data = report.model_dump(mode="json")
    data["received_at"] = datetime.now(timezone.utc).isoformat()
    remote_agents[report.agent_id] = data
    for alert in report.alerts:
        alert_key = f"{report.agent_id}:{alert.get('id', '')}"
        existing = remote_alerts.get(alert_key)
        stored = {
            **alert, "id": alert_key, "agent_id": report.agent_id,
            "hostname": report.hostname,
        }
        if existing:
            stored["analysis"] = existing["analysis"]
        elif alert.get("status") in {"active", "observed"} and settings.openai_api_key:
            stored["analysis"] = await asyncio.to_thread(
                monitor._analyze, alert.get("title", "Infrastructure event"),
                alert.get("detail", ""),
            )
        remote_alerts[alert_key] = stored
    while len(remote_alerts) > MAX_REMOTE_ALERTS:
        remote_alerts.pop(next(iter(remote_alerts)))
    return {"accepted": True, "agent_id": report.agent_id}


@app.get("/health")
async def health():
    return {"status": "ok"}
