import asyncio
import json
import logging
import socket
import subprocess
import sys
import uuid
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Any

import httpx
import psutil
from openai import OpenAI

from app.config import Settings

logger = logging.getLogger(__name__)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Monitor:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.metrics: dict[str, Any] = {}
        self.targets: list[dict[str, Any]] = []
        self.events: list[dict[str, Any]] = []
        self.event_log_status = "waiting"
        self.alerts: deque[dict[str, Any]] = deque(maxlen=100)
        self.history: deque[dict[str, Any]] = deque(maxlen=60)
        self._active: dict[str, str] = {}
        self._seen_events: deque[str] = deque(maxlen=500)
        self._seen_event_ids: set[str] = set()
        self._samples: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=12))
        self._lock = asyncio.Lock()
        self._client = httpx.AsyncClient(timeout=settings.api_timeout, follow_redirects=True)
        self._openai = OpenAI(api_key=settings.openai_api_key) if settings.openai_api_key else None

    async def close(self) -> None:
        await self._client.aclose()

    async def collect(self) -> None:
        now = utc_now()
        cpu = psutil.cpu_percent(interval=None)
        memory = psutil.virtual_memory()
        disks = []
        for partition in psutil.disk_partitions(all=False):
            try:
                usage = psutil.disk_usage(partition.mountpoint)
            except (PermissionError, OSError):
                continue
            disks.append({
                "name": partition.device or partition.mountpoint,
                "mountpoint": partition.mountpoint,
                "used_percent": usage.percent,
                "used_gb": round(usage.used / 1024**3, 1),
                "total_gb": round(usage.total / 1024**3, 1),
            })

        self.metrics = {
            "timestamp": now,
            "hostname": socket.gethostname(),
            "cpu_percent": cpu,
            "memory_percent": memory.percent,
            "memory_used_gb": round(memory.used / 1024**3, 1),
            "memory_total_gb": round(memory.total / 1024**3, 1),
            "disks": disks,
        }
        self.history.append({
            "timestamp": now, "cpu_percent": cpu, "memory_percent": memory.percent,
            "disk_percent": max((d["used_percent"] for d in disks), default=0),
        })

        targets, event_result = await asyncio.gather(
            self._check_targets(), asyncio.to_thread(self._read_windows_events),
        )
        events, self.event_log_status = event_result
        self.targets, self.events = targets, events
        async with self._lock:
            await self._evaluate_thresholds(disks)
            for target in targets:
                if not target["healthy"]:
                    await self._raise_alert(
                        f"target:{target['id']}", "target_unavailable",
                        f"{target['name']} is unavailable", target["detail"],
                    )
                else:
                    self._resolve(f"target:{target['id']}")
            for event in events:
                event_key = f"{event['source']}:{event['id']}"
                if event_key in self._seen_event_ids:
                    continue
                if len(self._seen_events) == self._seen_events.maxlen:
                    self._seen_event_ids.discard(self._seen_events[0])
                self._seen_events.append(event_key)
                self._seen_event_ids.add(event_key)
                title = f"Windows {event['level']} event: {event['source']}"
                detail = event["message"]
                analysis = await asyncio.to_thread(self._analyze, title, detail)
                self.alerts.appendleft({
                    "id": str(uuid.uuid4()), "kind": "windows_event",
                    "title": title, "detail": detail, "analysis": analysis,
                    "created_at": utc_now(), "status": "observed",
                })

    async def _evaluate_thresholds(self, disks: list[dict[str, Any]]) -> None:
        checks = [
            ("cpu", self.metrics["cpu_percent"], self.settings.cpu_threshold, "CPU"),
            ("memory", self.metrics["memory_percent"], self.settings.memory_threshold, "Memory"),
        ]
        checks.extend((f"disk:{d['mountpoint']}", d["used_percent"], self.settings.disk_threshold,
                       f"Disk {d['mountpoint']}") for d in disks)
        for key, value, threshold, label in checks:
            self._samples[key].append(value)
            if value >= threshold:
                await self._raise_alert(key, "threshold", f"{label} usage is high",
                                        f"{value:.1f}% used; configured limit is {threshold:.1f}%.")
            elif len(self._samples[key]) >= 6:
                values = list(self._samples[key])
                baseline = sum(values[:-1]) / (len(values) - 1)
                if value >= max(threshold * 0.75, baseline * 1.5) and value - baseline >= 15:
                    await self._raise_alert(key, "anomaly", f"Unusual {label.lower()} increase",
                                            f"Latest reading {value:.1f}% versus recent average {baseline:.1f}%.")
                else:
                    self._resolve(key)
            else:
                self._resolve(key)

    async def _raise_alert(self, key: str, kind: str, title: str, detail: str) -> None:
        if key in self._active:
            return
        alert_id = str(uuid.uuid4())
        self._active[key] = alert_id
        analysis = await asyncio.to_thread(self._analyze, title, detail)
        self.alerts.appendleft({
            "id": alert_id, "kind": kind, "title": title, "detail": detail,
            "analysis": analysis, "created_at": utc_now(), "status": "active",
        })

    def _resolve(self, key: str) -> None:
        alert_id = self._active.pop(key, None)
        if alert_id:
            for alert in self.alerts:
                if alert["id"] == alert_id:
                    alert["status"] = "resolved"
                    alert["resolved_at"] = utc_now()
                    break

    def _analyze(self, title: str, detail: str) -> str:
        if not self._openai:
            return "AI analysis is disabled. Configure OPENAI_API_KEY to enable incident guidance."
        try:
            response = self._openai.chat.completions.create(
                model=self.settings.openai_model,
                temperature=0.2,
                max_tokens=120,
                messages=[
                    {"role": "system", "content": "You are an infrastructure reliability assistant. In 1-2 concise sentences, explain likely impact and the safest next diagnostic step. Do not claim certainty."},
                    {"role": "user", "content": f"Incident: {title}\nSignal: {detail}"},
                ],
            )
            return response.choices[0].message.content or "No analysis was returned."
        except Exception:
            logger.exception("OpenAI incident analysis failed")
            return "AI analysis is temporarily unavailable; review the signal and verify the affected service."

    async def _check_targets(self) -> list[dict[str, Any]]:
        targets = []
        for item in self.settings.databases:
            name, host, port = item.get("name", "Database"), item.get("host"), item.get("port")
            targets.append(await asyncio.to_thread(self._check_tcp, "database", name, host, port))
        for item in self.settings.apis:
            targets.append(await self._check_http("api", item))
        for item in self.settings.applications:
            if item.get("url"):
                targets.append(await self._check_http("application", item))
            elif item.get("process_name"):
                targets.append(self._check_process(item))
        return targets

    @staticmethod
    def _check_tcp(kind: str, name: str, host: str | None, port: int | None) -> dict[str, Any]:
        target_id = f"{kind}:{name}"
        try:
            if not host or not port:
                raise ValueError("Both host and port are required")
            with socket.create_connection((host, int(port)), timeout=3):
                return {"id": target_id, "name": name, "kind": kind, "healthy": True, "detail": f"TCP connection to {host}:{port} succeeded"}
        except (OSError, ValueError, TypeError) as exc:
            return {"id": target_id, "name": name, "kind": kind, "healthy": False, "detail": str(exc)}

    async def _check_http(self, kind: str, item: dict[str, Any]) -> dict[str, Any]:
        name, url = item.get("name", kind.title()), item.get("url")
        target_id = f"{kind}:{name}"
        try:
            if not url:
                raise ValueError("URL is required")
            response = await self._client.get(url)
            healthy = response.is_success
            return {"id": target_id, "name": name, "kind": kind, "healthy": healthy,
                    "detail": f"HTTP {response.status_code}", "status_code": response.status_code}
        except (httpx.HTTPError, ValueError) as exc:
            return {"id": target_id, "name": name, "kind": kind, "healthy": False, "detail": str(exc)}

    @staticmethod
    def _check_process(item: dict[str, Any]) -> dict[str, Any]:
        name, expected = item.get("name", item.get("process_name", "Application")), item["process_name"].lower()
        try:
            found = any((process.info.get("name") or "").lower() == expected
                        for process in psutil.process_iter(["name"]))
        except (psutil.Error, OSError):
            found = False
        return {"id": f"application:{name}", "name": name, "kind": "application",
                "healthy": found, "detail": f"Process {expected} {'is running' if found else 'was not found'}"}

    @staticmethod
    def _read_windows_events() -> tuple[list[dict[str, Any]], str]:
        if sys.platform != "win32":
            return [], "unsupported"
        script = (
            "$events = Get-WinEvent -FilterHashtable @{LogName='System','Application';"
            "Level=1,2; StartTime=(Get-Date).AddMinutes(-5)} -MaxEvents 20 "
            "-ErrorAction SilentlyContinue; $events | Select-Object -Property "
            "@{n='id';e={$_.RecordId}},@{n='level';e={$_.LevelDisplayName}},"
            "@{n='time_created';e={$_.TimeCreated.ToString('o')}},"
            "@{n='source';e={$_.ProviderName}},@{n='message';e={$_.Message}} | ConvertTo-Json -Compress"
        )
        try:
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, text=True, timeout=8, check=False,
            )
            if result.returncode or not result.stdout.strip():
                if result.returncode:
                    logger.warning("Windows event-log query exited with code %s: %s",
                                   result.returncode, result.stderr.strip())
                    return [], "unavailable"
                return [], "active"
            raw = json.loads(result.stdout)
            return (raw if isinstance(raw, list) else [raw]), "active"
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            logger.exception("Unable to read recent Windows event logs")
            return [], "unavailable"
