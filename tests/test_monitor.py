import asyncio
from dataclasses import replace
from unittest.mock import patch

import pytest

from app import main as main_module
from app.config import Settings
from app.monitor import Monitor
from fastapi import HTTPException


def settings(**overrides):
    values = dict(
        poll_interval=30, cpu_threshold=85, memory_threshold=90, disk_threshold=90,
        api_timeout=2, openai_api_key=None, openai_model="gpt-4o-mini",
        agent_ingest_token=None, central_api_url=None, agent_id=None,
        databases=[], apis=[], applications=[],
    )
    values.update(overrides)
    return Settings(**values)


def test_settings_reject_malformed_target_json():
    with patch.dict("os.environ", {"MONITOR_APIS": "{bad"}):
        with pytest.raises(ValueError, match="MONITOR_APIS"):
            Settings.from_env()


def test_settings_load_dotenv_file(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("OPENAI_API_KEY=test-key\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert Settings.from_env().openai_api_key == "test-key"


def test_cpu_threshold_alert_is_created_once_and_resolved():
    async def scenario():
        monitor = Monitor(settings())
        monitor.metrics = {"cpu_percent": 92, "memory_percent": 20}
        await monitor._evaluate_thresholds([])
        await monitor._evaluate_thresholds([])
        assert len(monitor.alerts) == 1
        assert monitor.alerts[0]["kind"] == "threshold"

        monitor.metrics["cpu_percent"] = 20
        monitor._samples["cpu"].append(20)
        await monitor._evaluate_thresholds([])
        assert monitor.alerts[0]["status"] == "resolved"
        await monitor.close()

    asyncio.run(scenario())


def test_tcp_probe_reports_missing_configuration():
    result = Monitor._check_tcp("database", "db", None, None)
    assert result["healthy"] is False
    assert result["detail"] == "Both host and port are required"


def test_windows_event_collection_reports_unsupported_platform():
    with patch("app.monitor.sys.platform", "linux"):
        assert Monitor._read_windows_events() == ([], "unsupported")


def test_agent_ingest_requires_configured_matching_bearer_token():
    with pytest.raises(HTTPException) as missing:
        main_module.verify_agent_token("Bearer secret", None)
    assert missing.value.status_code == 503

    with pytest.raises(HTTPException) as invalid:
        main_module.verify_agent_token("Bearer wrong", "secret")
    assert invalid.value.status_code == 401

    assert main_module.verify_agent_token("Bearer secret", "secret") is None


def test_agent_heartbeat_appears_in_central_fleet():
    async def scenario():
        original_settings = main_module.settings
        main_module.settings = replace(original_settings, agent_ingest_token="test-token")
        report = main_module.AgentReport(
            agent_id="azure-web-01",
            hostname="azure-web-01",
            metrics={"cpu_percent": 21, "memory_percent": 46},
            targets=[{
                "id": "api:orders", "name": "Orders API", "kind": "api",
                "healthy": True, "detail": "HTTP 200",
            }],
            events=[],
            event_log_status="active",
            alerts=[{
                "id": "incident-1", "kind": "threshold", "title": "CPU high",
                "detail": "91% used", "analysis": "Check the busy process.",
                "created_at": "2026-12-02T06:00:00+00:00", "status": "active",
            }],
        )
        try:
            response = await main_module.receive_agent_report(report, "Bearer test-token")
            fleet = await main_module.status()
            assert response == {"accepted": True, "agent_id": "azure-web-01"}
            assert any(agent["agent_id"] == "azure-web-01" for agent in fleet["agents"])
            assert any(target["name"] == "azure-web-01 · Orders API" for target in fleet["targets"])
            assert any(alert["hostname"] == "azure-web-01" for alert in fleet["alerts"])
        finally:
            main_module.remote_agents.pop("azure-web-01", None)
            main_module.remote_alerts.pop("azure-web-01:incident-1", None)
            main_module.settings = original_settings

    asyncio.run(scenario())
