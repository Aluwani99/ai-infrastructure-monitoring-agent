const $ = id => document.getElementById(id);
function setMetric(id, meter, state, value) {
  $(id).textContent = Math.round(value ?? 0);
  $(meter).style.width = `${Math.max(0, Math.min(100, value ?? 0))}%`;
  const el = $(state);
  el.textContent = value >= 90 ? "CRITICAL" : value >= 75 ? "ELEVATED" : "NOMINAL";
  el.className = `state ${value >= 90 ? "critical" : value >= 75 ? "warn" : ""}`;
}
function drawChart(history) {
  const points = series => series.map((value, i) => `${(i / Math.max(series.length - 1, 1)) * 700},${220 - Math.max(0, Math.min(100, value)) * 2.2}`);
  const path = series => {
    const coords = points(series);
    return coords.length ? `M ${coords.join(" L ")}` : "";
  };
  const area = series => {
    const coords = points(series);
    return coords.length ? `M ${coords[0]} L ${coords.slice(1).join(" L ")} L 700,220 L 0,220 Z` : "";
  };
  const cpu = history.map(item => item.cpu_percent);
  const memory = history.map(item => item.memory_percent);
  $("cpu-line").setAttribute("d", path(cpu));
  $("memory-line").setAttribute("d", path(memory));
  $("cpu-area").setAttribute("d", area(cpu));
  $("memory-area").setAttribute("d", area(memory));
}
function renderServices(targets) {
  $("service-total").textContent = targets.length;
  const healthy = targets.filter(target => target.healthy).length;
  $("healthy-total").textContent = `${healthy} / ${targets.length} healthy`;
  $("service-list").innerHTML = targets.length ? targets.map(target => `
    <div class="service-row">
      <div><div class="service-name">${escapeHtml(target.name)}</div><div class="service-type">${escapeHtml(target.kind)}</div></div>
      <span class="service-status ${target.healthy ? "up" : "down"}"><i></i>${target.healthy ? "ONLINE" : "DOWN"}</span>
      <span class="service-detail" title="${escapeHtml(target.detail)}">${escapeHtml(target.detail)}</span>
    </div>`).join("") : '<div class="empty-state">No targets configured. Add probes in .env to monitor services.</div>';
}
function renderAgents(agents) {
  const online = agents.filter(agent => agent.status === "online").length;
  $("agent-count").textContent = `${online} / ${agents.length} online`;
  $("agent-list").innerHTML = agents.length ? agents.map(agent => {
    const metrics = agent.metrics || {};
    const diskPercent = Math.max(0, ...(metrics.disks || []).map(disk => disk.used_percent));
    const lastSeen = agent.last_seen ? new Date(agent.last_seen).toLocaleTimeString() : "No heartbeat";
    return `
      <div class="fleet-row">
        <div class="fleet-host"><b>${escapeHtml(agent.hostname)}</b><small>${escapeHtml(agent.agent_id)}</small></div>
        <span class="fleet-status ${agent.status === "online" ? "online" : "offline"}"><i></i>${escapeHtml(agent.status)}</span>
        <span class="fleet-metric">CPU <b>${Math.round(metrics.cpu_percent ?? 0)}%</b></span>
        <span class="fleet-metric">Memory <b>${Math.round(metrics.memory_percent ?? 0)}%</b></span>
        <span class="fleet-metric">Disk <b>${Math.round(diskPercent)}%</b></span>
        <span class="fleet-event">${escapeHtml(agent.event_log_status || "waiting")} logs</span>
        <span class="fleet-seen">${escapeHtml(lastSeen)}</span>
      </div>`;
  }).join("") : '<div class="empty-state">No reporting agents yet. Configure a central URL and token on each Windows Server.</div>';
}
function renderAlerts(alerts) {
  const active = alerts.filter(alert => alert.status === "active");
  $("alert-count").textContent = active.length;
  $("nav-count").textContent = active.length;
  $("alert-summary").textContent = active.length ? `${active.length} need attention` : "No active incidents";
  $("feed-count").textContent = `${alerts.length} EVENTS`;
  $("alert-list").innerHTML = alerts.length ? alerts.slice(0, 12).map(alert => `
    <div class="alert-row">
      <div class="alert-mark ${escapeHtml(alert.kind)}">${alert.status === "resolved" ? "✓" : alert.kind === "windows_event" ? "⌘" : "!"}</div>
      <div><div class="alert-title">${alert.hostname ? `${escapeHtml(alert.hostname)} · ` : ""}${escapeHtml(alert.title)}</div><div class="alert-time">${new Date(alert.created_at).toLocaleString()}</div></div>
      <div class="alert-detail">${escapeHtml(alert.detail)}</div>
      <div class="resolved-badge">${alert.status === "resolved" ? "RESOLVED" : alert.status === "observed" ? "OBSERVED" : "ACTIVE"}</div>
      <div class="alert-analysis">${escapeHtml(alert.analysis || "")}</div>
    </div>`).join("") : '<div class="empty-state">No incidents detected. Your infrastructure looks calm.</div>';
}
function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, char => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[char]);
}
async function loadStatus() {
  try {
    const response = await fetch("/api/status", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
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
    drawChart(data.history || []);
    renderAgents(data.agents || []);
    renderServices(data.targets || []);
    renderAlerts(data.alerts || []);
    const eventStatus = $("event-log-status");
    const eventLogState = data.event_log_status || "waiting";
    eventStatus.innerHTML = `<i></i> Windows logs: ${eventLogState}`;
    eventStatus.classList.toggle("enabled", eventLogState === "active");
    eventStatus.classList.toggle("unavailable", eventLogState === "unavailable");
    $("ai-status").classList.toggle("enabled", data.ai_enabled);
    $("ai-status").innerHTML = `<i></i> AI analysis ${data.ai_enabled ? "enabled" : "off"}`;
  } catch (error) {
    $("agent-state").textContent = "Collector unavailable";
    $("updated").textContent = "connection lost";
    console.error("Could not load monitoring status:", error);
  }
}
loadStatus();
setInterval(loadStatus, 5000);
