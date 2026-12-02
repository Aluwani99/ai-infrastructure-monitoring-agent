import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from dotenv import load_dotenv


def _json_list(name: str) -> list[dict[str, Any]]:
    raw = os.getenv(name, "[]")
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{name} must be a valid JSON array") from exc
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise ValueError(f"{name} must be a JSON array of objects")
    return value


@dataclass(frozen=True)
class Settings:
    poll_interval: int
    cpu_threshold: float
    memory_threshold: float
    disk_threshold: float
    api_timeout: float
    openai_api_key: str | None
    openai_model: str
    agent_ingest_token: str | None
    central_api_url: str | None
    agent_id: str | None
    databases: list[dict[str, Any]]
    apis: list[dict[str, Any]]
    applications: list[dict[str, Any]]

    @classmethod
    def from_env(cls) -> "Settings":
        load_dotenv(Path.cwd() / ".env")
        return cls(
            poll_interval=max(5, int(os.getenv("POLL_INTERVAL_SECONDS", "30"))),
            cpu_threshold=float(os.getenv("CPU_THRESHOLD_PERCENT", "85")),
            memory_threshold=float(os.getenv("MEMORY_THRESHOLD_PERCENT", "90")),
            disk_threshold=float(os.getenv("DISK_THRESHOLD_PERCENT", "90")),
            api_timeout=max(1.0, float(os.getenv("API_TIMEOUT_SECONDS", "5"))),
            openai_api_key=os.getenv("OPENAI_API_KEY") or None,
            openai_model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
            agent_ingest_token=os.getenv("AGENT_INGEST_TOKEN") or None,
            central_api_url=os.getenv("CENTRAL_API_URL") or None,
            agent_id=os.getenv("AGENT_ID") or None,
            databases=_json_list("MONITOR_DATABASES"),
            apis=_json_list("MONITOR_APIS"),
            applications=_json_list("MONITOR_APPLICATIONS"),
        )
