# Infrastructure Sentinel

A Windows-oriented infrastructure monitoring MVP with a live white-and-blue dashboard, threshold and trend alerts, service availability probes, recent Windows event-log signals, and optional OpenAI incident analysis.

## What is monitored

- Host CPU, memory, and mounted disk utilization through `psutil`.
- Configured database host/port TCP reachability. This does **not** authenticate to a database or run a query.
- Configured API/application HTTP health URLs and local application process names.
- Recent Warning/Error/Critical events in the Windows System and Application event logs (last five minutes, up to 20 results).
- Configured resource thresholds and rising resource trends against recent samples.
- Central host plus any Windows Server agents that are configured and actively reporting.

Azure Windows VMs and on-premises Windows Servers can report through the same agent. This is **not** automatic cloud discovery: install and configure the agent on each server. Azure Activity Log, Azure Resource Health, and Log Analytics are not queried; this agent monitors the Windows guest OS and its event logs. Hosts that stop reporting are marked offline rather than treated as healthy.

No data is sent to OpenAI unless `OPENAI_API_KEY` is configured on the central server; when enabled, new remote and local alert descriptions are sent for brief analysis. Without a key, monitoring still works and the dashboard shows AI analysis is off. This MVP keeps metrics, agent heartbeats, and alerts in memory; they reset when the central service restarts.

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

On the **central server**, set a long random `AGENT_INGEST_TOKEN` in `.env`, then start the dashboard and collector. To accept remote agents, make the service reachable only over a private network/VPN or HTTPS reverse proxy and restrict inbound access with the host firewall. The dashboard itself is not authenticated, so do not expose it directly to the public internet.

```powershell
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open the central server URL in a browser. The API status is at `/api/status`, and `/health` is the service liveness endpoint.

## Add Azure or on-premises Windows Servers

On each Windows Server, install the project and dependencies using the same virtual environment steps above. Copy `.env.example` to `.env`, then set:

```dotenv
CENTRAL_API_URL=https://monitor.example.internal
AGENT_INGEST_TOKEN=<same secret configured on the central server>
AGENT_ID=azure-prod-web-01
```

Use a unique `AGENT_ID` per host. Keep the token secret and send reports over HTTPS or a trusted private network. Start the reporting agent:

```powershell
py -m app.agent
```

Run the agent under an appropriate Windows service manager or Task Scheduler startup task for continuous collection. The dashboard links each reporting server to its own workspace page, with host-specific CPU, memory, disk, event-log state, probes, and alerts. No charts are shown. Agents that miss three polling intervals (at least 90 seconds) appear offline. The central server only accepts reports when `AGENT_INGEST_TOKEN` is configured.

The collector also runs on non-Windows systems for host metrics and configured HTTP/TCP/process checks. Windows event-log collection is Windows-only. Event access depends on the account running the service and PowerShell availability.

## Configuration

See `.env.example` for threshold defaults and supported settings. Polling is clamped to at least five seconds. HTTP probes use the configured timeout; database checks use TCP reachability only. Resource trends are heuristic signals, not forecasts or guarantees that a failure will occur.

## Tests

```powershell
pytest
```
