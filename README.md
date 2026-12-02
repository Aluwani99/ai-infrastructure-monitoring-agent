# Infrastructure Sentinel

A Windows-oriented infrastructure monitoring MVP with a live dark dashboard, threshold and trend alerts, service availability probes, recent Windows event-log signals, and optional OpenAI incident analysis.

## What is monitored

- Host CPU, memory, and mounted disk utilization through `psutil`.
- Configured database host/port TCP reachability. This does **not** authenticate to a database or run a query.
- Configured API/application HTTP health URLs and local application process names.
- Recent Warning/Error/Critical events in the Windows System and Application event logs (last five minutes, up to 20 results).
- Configured resource thresholds and rising resource trends against recent samples.

Only the local host and targets explicitly listed in configuration are monitored. No data is sent to OpenAI unless `OPENAI_API_KEY` is configured; when enabled, alert descriptions are sent for brief analysis. Without a key, all monitoring still works and the dashboard clearly shows AI analysis is off. This MVP keeps metrics and alerts in memory; they reset when the service restarts.

## Run on Windows

Use Python 3.10 or later:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[test]"
Copy-Item .env.example .env
```

Edit `.env` as needed. Target lists are JSON arrays:

```dotenv
MONITOR_DATABASES=[{"name":"Local PostgreSQL","host":"127.0.0.1","port":5432}]
MONITOR_APIS=[{"name":"Payments API","url":"https://example.com/health"}]
MONITOR_APPLICATIONS=[{"name":"Web frontend","url":"http://127.0.0.1:8080/health"},{"name":"Worker","process_name":"worker.exe"}]
```

Then start the dashboard and collector:

```powershell
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000>. The API status is at `/api/status`, and `/health` is the service liveness endpoint. Keep the server bound to localhost unless you add authentication and network controls; the dashboard/API are not authenticated.

The collector also runs on non-Windows systems for host metrics and configured HTTP/TCP/process checks. Windows event-log collection is Windows-only. Event access depends on the account running the service and PowerShell availability.

## Configuration

See `.env.example` for threshold defaults and supported settings. Polling is clamped to at least five seconds. HTTP probes use the configured timeout; database checks use TCP reachability only. Resource trends are heuristic signals, not forecasts or guarantees that a failure will occur.

## Tests

```powershell
pytest
```
