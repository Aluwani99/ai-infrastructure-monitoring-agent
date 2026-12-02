import asyncio
from unittest.mock import patch

import pytest

from app.config import Settings
from app.monitor import Monitor


def settings(**overrides):
    values = dict(
        poll_interval=30, cpu_threshold=85, memory_threshold=90, disk_threshold=90,
        api_timeout=2, openai_api_key=None, openai_model="gpt-4o-mini",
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
