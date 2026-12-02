import asyncio
import logging
import socket

import httpx

from app.config import Settings
from app.monitor import Monitor

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


async def run_agent() -> None:
    settings = Settings.from_env()
    if not settings.central_api_url:
        raise RuntimeError("CENTRAL_API_URL is required for a reporting agent")
    if not settings.agent_ingest_token:
        raise RuntimeError("AGENT_INGEST_TOKEN is required for a reporting agent")

    monitor = Monitor(settings)
    endpoint = f"{settings.central_api_url.rstrip('/')}/api/agents/report"
    headers = {"Authorization": f"Bearer {settings.agent_ingest_token}"}
    agent_id = settings.agent_id or socket.gethostname()
    try:
        async with httpx.AsyncClient(timeout=max(settings.api_timeout, 10)) as client:
            while True:
                await monitor.collect()
                report = {
                    "agent_id": agent_id,
                    "hostname": monitor.metrics["hostname"],
                    "metrics": monitor.metrics,
                    "targets": monitor.targets,
                    "events": monitor.events,
                    "event_log_status": monitor.event_log_status,
                    "alerts": list(monitor.alerts),
                }
                try:
                    response = await client.post(endpoint, json=report, headers=headers)
                    response.raise_for_status()
                    logger.info("Reported telemetry for %s", agent_id)
                except httpx.HTTPError:
                    logger.exception("Could not report telemetry for %s", agent_id)
                await asyncio.sleep(settings.poll_interval)
    finally:
        await monitor.close()


if __name__ == "__main__":
    asyncio.run(run_agent())
