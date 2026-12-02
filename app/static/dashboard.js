const $ = id => document.getElementById(id);
let latestStatus = {};

function setMetric(id, meter, state, value) {
  const numeric = value ?? 0;
  $(id).textContent = Math.round(numeric);
  $(meter).style.width = `${Math.max(0, Math.min(100, numeric))}%`;
  const label = $(state);
  label.textContent = numeric >= 90 ? "CRITICAL" : numeric >= 75 ? "ELEVATED" : "NOMINAL";
  label.className = `state ${numeric >= 90 ? "critical" : numeric >= 75 ? "warn" : ""}`;
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, char => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}

function serviceRows(targets, emptyMessage) {
  return targets.length ? targets.map(target => `
    <div class="service-row">
      <div><div class="service-name">${escapeHtml(target.name)}</div><div class="service-type">${escapeHtml(target.kind)}</div></div>
      <span class="service-status ${target.healthy ? "up" : "down"}"><i></i>${target.healthy ? "ONLINE" : "DOWN"}</span>
      <span class="service-detail" title="${escapeHtml(target.detail)}">${escapeHtml(target.detail)}</span>
    </div>`).join("") : `<div class="empty-state">${escapeHtml(emptyMessage)}</div>`;
}

function alertRows(alerts) {
  return alerts.length ? alerts.slice(0, 12).map(alert => `
    <div class="alert-row">
      <div class="alert-mark ${escapeHtml(alert.kind)}">${alert.status === "resolved" ? "✓" : alert.kind === "windows_event" ? "⌘" : "!"}</div>
      <div><div class="alert-title">${alert.hostname ? `${escapeHtml(alert.hostname)} · ` : ""}${escapeHtml(alert.title)}</div><div class="alert-time">${new Date(alert.created_at).toLocaleString()}</div></div>
      <div class="alert-detail">${escapeHtml(alert.detail)}</div>
      <div class="resolved-badge">${alert.status === "resolved" ? "RESOLVED" : alert.status === "observed" ? "OBSERVED" : "ACTIVE"}</div>
      <div class="alert-analysis">${escapeHtml(alert.analysis || "")}</div>
    </div>`).join("") : '<div class="empty-state">No incidents reported.</div>';
}

function renderServices(targets) {
  $("service-total").textContent = targets.length;
  const healthy = targets.filter(target => target.healthy).length;
  $("healthy-total").textContent = `${healthy} / ${targets.length} healthy`;
  $("service-list").innerHTML = serviceRows(targets, "No targets configured. Add probes in .env to monitor services.");
}

function renderAgents(agents) {
  const online = agents.filter(agent => agent.status === "online").length;
  $("agent-count").textContent = `${online} / ${agents.length} online`;
  $("agent-list").innerHTML = agents.length ? agents.map(agent => {
    const metrics = agent.metrics || {};
    const diskPercent = Math.max(0, ...(metrics.disks || []).map(disk => disk.used_percent));
    const lastSeen = agent.last_seen ? new Date(agent.last_seen).toLocaleTimeString() : "No heartbeat";
    return `
      <a class="fleet-row" href="#server/${encodeURIComponent(agent.agent_id)}">
        <span class="fleet-host"><b>${escapeHtml(agent.hostname)}</b><small>${escapeHtml(agent.agent_id)}</small></span>
        <span class="fleet-status ${agent.status === "online" ? "online" : "offline"}"><i></i>${escapeHtml(agent.status)}</span>
        <span class="fleet-metric">CPU <b>${Math.round(metrics.cpu_percent ?? 0)}%</b></span>
        <span class="fleet-metric">Memory <b>${Math.round(metrics.memory_percent ?? 0)}%</b></span>
        <span class="fleet-metric">Disk <b>${Math.round(diskPercent)}%</b></span>
        <span class="fleet-event">${escapeHtml(agent.event_log_status || "waiting")} logs</span>
        <span class="fleet-seen">${escapeHtml(lastSeen)}</span>
      </a>`;
  }).join("") : '<div class="empty-state">No reporting agents yet. Configure a central URL and token on each Windows Server.</div>';
}

function renderAlerts(alerts) {
  const active = alerts.filter(alert => alert.status === "active");
  $("alert-count").textContent = active.length;
  $("nav-count").textContent = active.length;
  $("alert-summary").textContent = active.length ? `${active.length} need attention` : "No active incidents";
  $("feed-count").textContent = `${alerts.length} EVENTS`;
  $("alert-list").innerHTML = alertRows(alerts);
}

function serverEvents(agent, events) {
  return events.filter(event => agent.agent_id === "local"
    ? !event.agent_id
    : event.agent_id === agent.agent_id);
}

function serverAlerts(agent, alerts) {
  return alerts.filter(alert => agent.agent_id === "local"
    ? !alert.agent_id && !alert.hostname
    : alert.agent_id === agent.agent_id);
}

function renderServerPage(data) {
  const match = window.location.hash.match(/^#server\/(.+)$/);
  const overviewPage = $("overview-page");
  const serverPage = $("server-page");
  const isServerPage = Boolean(match);
  overviewPage.hidden = isServerPage;
  serverPage.hidden = !isServerPage;
  $("nav-overview").classList.toggle("active", !isServerPage);
  $("nav-servers").classList.toggle("active", isServerPage);

  if (!isServerPage) {
    $("breadcrumb").innerHTML = "Workspace <span>/</span> Overview";
    document.title = "Infrastructure Sentinel";
    return;
  }

  let agentId;
  try {
    agentId = decodeURIComponent(match[1]);
  } catch {
    agentId = match[1];
  }
  const agent = (data.agents || []).find(item => item.agent_id === agentId);
  if (!agent) {
    $("breadcrumb").textContent = "Workspace / Server unavailable";
    $("server-title").textContent = "Server not found";
    $("server-subheading").textContent = "This server has not reported to the central monitor.";
    $("server-status").className = "fleet-status offline";
    $("server-status").innerHTML = "<i></i> NOT REPORTING";
    $("server-last-seen").textContent = "No heartbeat";
    for (const id of ["server-cpu", "server-memory", "server-disk"]) $(id).textContent = "--";
    for (const id of ["server-cpu-meter", "server-memory-meter", "server-disk-meter"]) $(id).style.width = "0";
    $("server-event-state").textContent = "OFFLINE";
    $("server-event-detail").textContent = "No agent report received";
    $("server-service-total").textContent = "0";
    $("server-event-total").textContent = "0";
    $("server-alert-total").textContent = "0 EVENTS";
    $("server-alert-count").textContent = "0 alerts";
    $("server-service-list").innerHTML = '<div class="empty-state">No server data available.</div>';
    $("server-event-list").innerHTML = '<div class="empty-state">No server data available.</div>';
    $("server-alert-list").innerHTML = '<div class="empty-state">No server data available.</div>';
    document.title = "Server unavailable · Infrastructure Sentinel";
    return;
  }

  const metrics = agent.metrics || {};
  const disks = metrics.disks || [];
  const highestDisk = disks.reduce((highest, disk) => disk.used_percent > (highest?.used_percent ?? -1) ? disk : highest, null);
  const events = serverEvents(agent, data.events || []);
  const alerts = serverAlerts(agent, data.alerts || []);
  const targets = (data.targets || []).filter(target => agent.agent_id === "local"
    ? !target.agent_id
    : target.agent_id === agent.agent_id);
  const logState = agent.event_log_status || "waiting";

  $("breadcrumb").textContent = `Workspace / ${agent.hostname}`;
  $("server-title").textContent = agent.hostname;
  $("server-subheading").textContent = agent.agent_id === "local"
    ? "Central monitoring host"
    : `Windows Server agent · ${agent.agent_id}`;
  $("server-status").className = `fleet-status ${agent.status === "online" ? "online" : "offline"}`;
  $("server-status").innerHTML = `<i></i> ${escapeHtml(agent.status.toUpperCase())}`;
  $("server-last-seen").textContent = agent.last_seen ? new Date(agent.last_seen).toLocaleString() : "No heartbeat";

  setMetric("server-cpu", "server-cpu-meter", "server-cpu-state", metrics.cpu_percent);
  setMetric("server-memory", "server-memory-meter", "server-memory-state", metrics.memory_percent);
  setMetric("server-disk", "server-disk-meter", "server-disk-state", highestDisk?.used_percent);
  $("server-memory-detail").textContent = `${metrics.memory_used_gb ?? "—"} / ${metrics.memory_total_gb ?? "—"} GB used`;
  $("server-disk-detail").textContent = highestDisk
    ? `${highestDisk.name} · ${highestDisk.used_gb} / ${highestDisk.total_gb} GB`
    : "No accessible volumes";
  $("server-event-state").textContent = logState.toUpperCase();
  $("server-event-detail").textContent = logState === "active" ? `${events.length} recent event(s)` : "Event collector status";
  $("server-alert-count").textContent = `${alerts.filter(alert => alert.status === "active").length} active`;
  $("server-service-total").textContent = targets.length;
  $("server-service-list").innerHTML = serviceRows(targets, "No checks configured for this server.");
  $("server-event-total").textContent = events.length;
  $("server-event-list").innerHTML = events.length ? events.slice(0, 20).map(event => `
    <article class="server-event-row">
      <div><b>${escapeHtml(event.level || "Event")}</b><span>${escapeHtml(event.source || "Windows")}</span></div>
      <time>${escapeHtml(event.time_created || event.created_at || "")}</time>
      <p>${escapeHtml(event.message || "No event description")}</p>
    </article>`).join("") : '<div class="empty-state">No recent events reported.</div>';
  $("server-alert-total").textContent = `${alerts.length} EVENTS`;
  $("server-alert-list").innerHTML = alertRows(alerts);
  document.title = `${agent.hostname} · Infrastructure Sentinel`;
}

async function loadStatus() {
  try {
    const response = await fetch("/api/status", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    latestStatus = data;
    const metrics = data.metrics || {};
    $("hostname").textContent = metrics.hostname || "Waiting for first sample";
    $("footer-host").textContent = metrics.hostname || "this host";
    $("interval").textContent = data.poll_interval;
    $("updated").textContent = metrics.timestamp ? new Date(metrics.timestamp).toLocaleTimeString() : "waiting";
    $("agent-state").textContent = metrics.timestamp ? "Collecting signals" : "Starting collector";
    setMetric("cpu", "cpu-meter", "cpu-state", metrics.cpu_percent);
    setMetric("memory", "memory-meter", "memory-state", metrics.memory_percent);
    $("memory-detail").textContent = `${metrics.memory_used_gb ?? "—"} / ${metrics.memory_total_gb ?? "—"} GB used`;
    const disks = metrics.disks || [];
    const maxDisk = Math.max(0, ...disks.map(disk => disk.used_percent));
    setMetric("disk", "disk-meter", "disk-state", maxDisk);
    $("disk-detail").textContent = disks.length ? `${disks.find(disk => disk.used_percent === maxDisk).name} · highest volume` : "No accessible volumes";
    renderAgents(data.agents || []);
    renderServices(data.targets || []);
    renderAlerts(data.alerts || []);
    const eventLogState = data.event_log_status || "waiting";
    $("event-log-status").innerHTML = `<i></i> Windows logs: ${escapeHtml(eventLogState)}`;
    $("event-log-status").classList.toggle("enabled", eventLogState === "active");
    $("event-log-status").classList.toggle("unavailable", eventLogState === "unavailable");
    $("ai-status").classList.toggle("enabled", data.ai_enabled);
    $("ai-status").innerHTML = `<i></i> AI analysis ${data.ai_enabled ? "enabled" : "off"}`;
    renderServerPage(data);
  } catch (error) {
    $("agent-state").textContent = "Collector unavailable";
    $("updated").textContent = "connection lost";
    console.error("Could not load monitoring status:", error);
  }
}

window.addEventListener("hashchange", () => renderServerPage(latestStatus));
renderServerPage(latestStatus);
loadStatus();
setInterval(loadStatus, 5000);
