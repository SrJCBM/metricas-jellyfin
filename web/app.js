const state = {
  view: "overview",
  refreshMs: 2000,
  timer: null,
  featuredIndex: 0,
  lastSessions: [],
  lastJellyfin: null,
  visibleSessions: [],
  sessionFilters: {
    method: "all",
    user: "all",
    device: "all",
    query: "",
  },
  historyRange: 15,
  historyData: null,
  paused: false,
  lastSuccessTs: 0,
};

const sessionTools = window.JellyfinSessionFilters || {
  applySessionFilters: (sessions) => sessions || [],
  sessionFilterOptions: () => ({ users: [], devices: [] }),
  sessionFilterSummary: (allSessions, visibleSessions) => ({
    total: (allSessions || []).length,
    visible: (visibleSessions || []).length,
    direct: 0,
    transcoding: 0,
    paused: 0,
  }),
};

const charts = {
  jfCpu:      { title: "Jellyfin · CPU",     sub: "proceso · % de núcleo",   unit: "%",    color: "#4a9e70", floorMax: 100, threshold: 90 },
  jfRamMb:    { title: "Jellyfin · RAM",     sub: "proceso · memoria RSS",   unit: " MB",  color: "#a078f0" },
  jfDiskRead: { title: "Jellyfin · Lectura", sub: "i/o del proceso",         unit: " MB/s",color: "#4a9e70" },
  streamMbps: { title: "Bitrate sesiones",   sub: "salida total a clientes", unit: " Mbps",color: "#a078f0" },
};

const historyCharts = {
  jfCpu:        { title: "Jellyfin CPU",       sub: "pico del proceso",        unit: "%",     color: "#4a9e70", floorMax: 100, threshold: 90 },
  jfRamMb:      { title: "Jellyfin RAM",       sub: "memoria privada",         unit: " MB",   color: "#a078f0" },
  streamMbps:   { title: "Bitrate sesiones",  sub: "trafico hacia clientes",  unit: " Mbps", color: "#c8780e" },
  gpu:          { title: "GPU",                sub: "uso de video",            unit: "%",     color: "#4a9e70", floorMax: 100, threshold: 90 },
  gpuTemp:      { title: "Temperatura GPU",    sub: "grados Celsius",          unit: " C",    color: "#e6b15e", threshold: 84 },
  transcoding:  { title: "Transcoding",        sub: "sesiones simultaneas",    unit: "",      color: "#a078f0", floorMax: 1 },
};

// sparkline config for metric cards (indices 4–7 of data.cards)
const metricSparklines = [
  { key: "jfCpu",      color: "#4a9e70" },
  { key: null,         color: "#a078f0" },
  { key: "jfDiskRead", color: "#4a9e70" },
  { key: "streamMbps", color: "#a078f0" },
];

const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function sparkPath(values, W, H) {
  if (!values || values.length < 2) return "";
  const lo = Math.min(...values), hi = Math.max(...values);
  const pad = (hi - lo) * 0.18 || 1;
  const a = lo - pad, b = hi + pad, rg = (b - a) || 1;
  const step = W / (values.length - 1);
  return values
    .map((v, i) => `${i ? "L" : "M"}${(i * step).toFixed(1)},${(H - ((v - a) / rg) * H).toFixed(1)}`)
    .join(" ");
}

function toneColor(tone) {
  const map = {
    ok:     "color:var(--teal)",
    warn:   "color:var(--amber)",
    danger: "color:var(--red)",
    info:   "color:var(--text)",
    muted:  "color:var(--muted)",
  };
  return map[tone] || "";
}

function optionHtml(value, label, selectedValue) {
  return `<option value="${escapeHtml(value)}"${value === selectedValue ? " selected" : ""}>${escapeHtml(label)}</option>`;
}

function setView(view) {
  state.view = view;
  $$(".nav-btn").forEach((btn) => {
    const active = btn.dataset.view === view;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-current", active ? "page" : "false");
  });
  $$(".view").forEach((sec) => {
    const active = sec.id === `${view}-view`;
    sec.classList.toggle("active", active);
    sec.setAttribute("aria-hidden", active ? "false" : "true");
  });
  const meta = {
    overview: ["Resumen",  "Consumo del proceso Jellyfin en tiempo real"],
    sessions: ["Sesiones", "Reproducciones activas en el servidor"],
    system:   ["Sistema",  "Host del equipo vs proceso Jellyfin"],
    history:  ["Historial", "Picos y tendencia del monitor"],
    status:   ["Estado",   "Configuración, alertas y eventos recientes"],
  };
  const [title, sub] = meta[view] || [view, ""];
  $("#view-title").textContent = title;
  $("#view-subtitle").textContent = sub;
  if (view === "history") fetchHistory();
}

function scheduleNext() {
  clearTimeout(state.timer);
  if (!state.paused) state.timer = setTimeout(fetchMetrics, state.refreshMs);
}

async function fetchMetrics() {
  try {
    const res = await fetch("/api/metrics", { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    render(await res.json());
  } catch (err) {
    renderFetchError(err);
  } finally {
    scheduleNext();
  }
}

// Toasts: avisos discretos ante eventos y alertas nuevos.
const seenNotices = { events: new Set(), alerts: new Set(), ready: false };

function showToast(source, message, tone = "info") {
  const stack = $("#toast-stack");
  if (!stack) return;
  const el = document.createElement("div");
  el.className = `toast ${tone}`;
  el.innerHTML = `<span class="toast-source">${escapeHtml(source)}</span><span class="toast-msg">${escapeHtml(message)}</span>`;
  stack.appendChild(el);
  while (stack.children.length > 4) stack.removeChild(stack.firstChild);
  setTimeout(() => {
    el.classList.add("out");
    setTimeout(() => el.remove(), 400);
  }, 6000);
}

function notifyChanges(data) {
  const events = data.events || [];
  const alerts = data.alerts || [];
  const eventKey = (ev) => `${ev.time}|${ev.source}|${ev.message}`;
  if (seenNotices.ready) {
    events
      .filter((ev) => !seenNotices.events.has(eventKey(ev)))
      .slice(0, 3)
      .reverse()
      .forEach((ev) => showToast(ev.source || "Evento", ev.message, ev.source === "Sesión" ? "ok" : "warn"));
    alerts
      .filter((alert) => !seenNotices.alerts.has(alert))
      .slice(0, 3)
      .forEach((alert) => showToast("Alerta", alert, "danger"));
  }
  seenNotices.events = new Set(events.map(eventKey));
  seenNotices.alerts = new Set(alerts);
  seenNotices.ready = true;
}

function renderSkeletons() {
  const card = `
    <article class="card skeleton" aria-hidden="true">
      <span class="sk-line w40"></span>
      <span class="sk-line w70 tall"></span>
      <span class="sk-line w55"></span>
    </article>`;
  $("#summary-cards").innerHTML = card.repeat(4);
  $("#metric-cards").innerHTML = card.repeat(4);
}

function render(data) {
  state.refreshMs = data.config?.refreshMs || state.refreshMs;
  state.lastSuccessTs = Date.now();
  notifyChanges(data);

  const activeCount = data.jellyfin?.counts?.active || 0;
  const online = !!data.jellyfin?.online;
  document.title = activeCount > 0
    ? `[${activeCount} sesión${activeCount !== 1 ? "es" : ""}] Jellyfin Monitor`
    : online ? "Jellyfin Monitor" : "[Offline] Jellyfin Monitor";

  const sel = $("#refresh-select");
  if (sel && document.activeElement !== sel) sel.value = String(state.refreshMs);

  $("#server-url").textContent = data.config?.url || "--";
  $("#clock").textContent = data.time || "--:--:--";

  const statusLabel = data.jellyfin?.status || "API";

  // Topbar pill
  const pill = $("#server-pill");
  pill.className = `pill ${online ? "ok" : "warn"}`;
  $("#pill-label").textContent = statusLabel;

  // Sidebar status
  const dot = $("#sidebar-dot");
  dot.className = `status-dot ${online ? "online" : "offline"}`;
  const sideText = $("#sidebar-status-text");
  sideText.textContent = statusLabel;
  sideText.style.color = online ? "var(--teal)" : "var(--red)";

  const serverName = data.jellyfin?.serverName || data.server?.ServerName || "";
  const version = data.jellyfin?.version || data.server?.Version || "";
  $("#sidebar-version").textContent = serverName
    ? `${serverName}${version ? " · " + version : ""}`
    : "--";

  renderCards(data.cards || [], data.history || {});
  renderSessions(data.jellyfin || {});
  renderMetrics(data);
  renderStatus(data);
  buildChartPanels();
  renderCharts(data.history || {});
  if (state.view === "history") fetchHistory();
}

function renderCards(cards, history) {
  const summary = cards.slice(0, 4);
  const metrics = cards.slice(4, 8);

  $("#summary-cards").innerHTML = summary
    .map(
      (card) => `
      <article class="card">
        <span class="label">${escapeHtml(card.title)}</span>
        <strong class="value" style="${toneColor(card.tone)}">${escapeHtml(card.value)}</strong>
        <span class="sub">${escapeHtml(card.subtitle)}</span>
      </article>`,
    )
    .join("");

  $("#metric-cards").innerHTML = metrics
    .map((card, i) => {
      const spark = metricSparklines[i];
      const values = spark?.key ? history[spark.key] || [] : [];
      const path = sparkPath(values, 56, 20);
      const sparkSvg = path
        ? `<svg viewBox="0 0 56 20" width="56" height="20" preserveAspectRatio="none" style="flex:none">` +
          `<path d="${path}" fill="none" stroke="${escapeHtml(spark.color)}" stroke-width="1.5" vector-effect="non-scaling-stroke"/></svg>`
        : "";
      return `
      <article class="card metric-card">
        <span class="label">${escapeHtml(card.title)}</span>
        <div class="card-value-row">
          <strong class="value" style="${toneColor(card.tone)}">${escapeHtml(card.value)}</strong>
          ${sparkSvg}
        </div>
        <span class="sub">${escapeHtml(card.subtitle)}</span>
      </article>`;
    })
    .join("");
}

function sessionCard(session, featured = false) {
  const isPaused = session.paused;
  const isTranscoding = session.isTranscoding;
  const initial = escapeHtml((session.user || "?").slice(0, 2).toUpperCase());
  const stateClass = isPaused ? "pause" : "play";
  const stateLabel = isPaused ? "Pausa" : "Reproduciendo";
  const typeClass = isTranscoding ? "transcoding" : "direct";
  const progress = Math.max(0, Math.min(100, session.progress || 0));

  // Split "H264 · 1920x1080 · kbps | FLAC …" into video / audio chips
  const [videoPart, audioPart] = (session.detail || "").split(" | ");
  const videoChip = videoPart ? `<span class="chip">${escapeHtml(videoPart)}</span>` : "";
  const audioChip = audioPart ? `<span class="chip">${escapeHtml(audioPart)}</span>` : "";
  const bitrateChip = session.bitrateKbps
    ? `<span class="chip strong">${escapeHtml((session.bitrateKbps / 1000).toFixed(1))} Mbps</span>`
    : "";

  if (featured) {
    return `
      <div class="featured-session">
        <div class="session-user">
          <div class="session-avatar">${initial}</div>
          <div class="session-user-info">
            <div class="session-user-name">${escapeHtml(session.user)}</div>
            <div class="session-user-device">${escapeHtml(session.device)} · ${escapeHtml(session.client)}</div>
          </div>
        </div>
        <div class="session-media">
          ${session.imageUrl
            ? `<img class="session-thumb" src="${escapeHtml(session.imageUrl)}" alt="" onerror="this.onerror=null;this.removeAttribute('src');this.style.backgroundImage='none'">`
            : `<div class="session-thumb"></div>`}
          <div class="session-media-info">
            <h4 class="session-title">${escapeHtml(session.title)}</h4>
            ${session.subtitle ? `<p class="session-subtitle">${escapeHtml(session.subtitle)}</p>` : ""}
            <span class="session-type-badge ${typeClass}">${escapeHtml(session.method || "")}</span>
          </div>
        </div>
        ${videoChip || audioChip ? `
        <div class="chips-section">
          <div class="chips-label">Detalle técnico</div>
          <div class="chips">${videoChip}${audioChip}${bitrateChip}</div>
        </div>` : ""}
        <div class="progress-section">
          <div class="progress-meta">
            <span>${escapeHtml(session.position)} · ${Math.round(progress)}%</span>
            <span>${escapeHtml(session.duration)}</span>
          </div>
          <div class="progress"><span style="width:${progress}%"></span></div>
        </div>
      </div>`;
  }

  return `
    <div class="session-card">
      <div class="session-card-top">
        <div class="session-avatar-lg">${initial}</div>
        <div class="session-card-info">
          <div class="session-card-title-row">
            <span class="session-card-title">${escapeHtml(session.title)}</span>
            <span class="session-type-badge ${typeClass}">${escapeHtml(session.method || "")}</span>
          </div>
          ${session.subtitle ? `<div class="session-card-subtitle">${escapeHtml(session.subtitle)}</div>` : ""}
          <div class="session-card-meta">${escapeHtml(session.user)} · ${escapeHtml(session.device)} · ${escapeHtml(session.client)}</div>
        </div>
        <div class="session-card-right">
          <span class="session-state-inline ${stateClass}">${stateLabel}</span>
          <span class="session-pct">${Math.round(progress)}%</span>
        </div>
      </div>
      ${videoChip || audioChip || bitrateChip ? `<div class="session-card-chips">${videoChip}${audioChip}${bitrateChip}</div>` : ""}
      <div class="session-card-detail">
        <span>${escapeHtml(session.position)} / ${escapeHtml(session.duration)}</span>
        <span>${isTranscoding ? "Requiere transcodificación" : "Reproducción directa"}</span>
      </div>
      <div class="progress"><span style="width:${progress}%"></span></div>
    </div>`;
}

function syncSessionFilterControls(options) {
  const userValues = options.users || [];
  const deviceValues = options.devices || [];
  if (!userValues.includes(state.sessionFilters.user)) state.sessionFilters.user = "all";
  if (!deviceValues.includes(state.sessionFilters.device)) state.sessionFilters.device = "all";

  const methodEl = $("#session-method-filter");
  const userEl = $("#session-user-filter");
  const deviceEl = $("#session-device-filter");
  const searchEl = $("#session-search");

  if (methodEl) methodEl.value = state.sessionFilters.method;
  if (userEl) {
    userEl.innerHTML = [
      optionHtml("all", "Todos los usuarios", state.sessionFilters.user),
      ...userValues.map((user) => optionHtml(user, user, state.sessionFilters.user)),
    ].join("");
  }
  if (deviceEl) {
    deviceEl.innerHTML = [
      optionHtml("all", "Todos los dispositivos", state.sessionFilters.device),
      ...deviceValues.map((device) => optionHtml(device, device, state.sessionFilters.device)),
    ].join("");
  }
  if (searchEl && document.activeElement !== searchEl) searchEl.value = state.sessionFilters.query;
}

function renderFeatured() {
  const sessions = state.lastSessions;
  const idx = state.featuredIndex;
  const total = sessions.length;

  const nav = $("#carousel-nav");
  if (nav) nav.style.display = total > 1 ? "flex" : "none";

  const posEl = $("#carousel-pos");
  if (posEl) posEl.textContent = `${idx + 1} / ${total}`;

  const badge = $("#session-state-badge");
  if (badge) {
    if (total > 0) {
      const s = sessions[idx];
      badge.textContent = s.paused ? "Pausa" : "Reproduciendo";
      badge.className = `session-state-badge ${s.paused ? "pause" : "play"}`;
    } else {
      badge.textContent = "";
      badge.className = "session-state-badge";
    }
  }

  const panel = $(".session-panel");
  if (panel) {
    const imageUrl = total > 0 ? sessions[idx].imageUrl : "";
    if (imageUrl) {
      panel.style.setProperty("--backdrop", `url("${imageUrl}")`);
      panel.classList.add("has-backdrop");
    } else {
      panel.classList.remove("has-backdrop");
      panel.style.removeProperty("--backdrop");
    }
  }

  const featuredEl = $("#featured-session");
  if (!featuredEl) return;
  if (total > 0) {
    featuredEl.innerHTML = sessionCard(sessions[idx], true);
    featuredEl.className = "";
  } else {
    featuredEl.innerHTML = "Sin sesiones activas";
    featuredEl.className = "featured-empty";
  }
}

function renderSessions(jellyfin) {
  const sessions = jellyfin.sessions || [];
  const counts = jellyfin.counts || { active: 0, paused: 0, direct: 0, transcoding: 0 };
  state.lastJellyfin = jellyfin;

  state.lastSessions = [...sessions].sort((a, b) =>
    `${a.user}${a.device}`.localeCompare(`${b.user}${b.device}`)
  );
  const options = sessionTools.sessionFilterOptions(state.lastSessions);
  syncSessionFilterControls(options);
  state.visibleSessions = sessionTools.applySessionFilters(state.lastSessions, state.sessionFilters);
  const summary = sessionTools.sessionFilterSummary(state.lastSessions, state.visibleSessions);
  state.featuredIndex = Math.min(state.featuredIndex, Math.max(0, state.lastSessions.length - 1));
  renderFeatured();

  $("#sessions-summary").textContent =
    `${summary.visible}/${summary.total} visibles · ${counts.active} activas · ${summary.direct} direct · ${summary.transcoding} transcoding · ${summary.paused} pausadas`;

  $("#sessions-list").innerHTML = state.visibleSessions.length
    ? state.visibleSessions.map((s) => sessionCard(s, false)).join("")
    : `<div class="featured-empty">${state.lastSessions.length ? "Sin resultados para esos filtros" : "Sin sesiones activas"}</div>`;
}

function rerenderSessionsWithFilters() {
  if (state.lastJellyfin) renderSessions(state.lastJellyfin);
}

function metricRowHtml(name, metric, opts = {}) {
  const percent = metric?.percent;
  const label = metric?.label ?? "--";
  const sub = opts.sub || "";
  const tone = opts.tone || metric?.tone || opts.color || "info";
  const width = percent == null ? 0 : Math.max(2, Math.min(100, Number(percent)));
  const hasBar = percent != null;
  return `
    <div class="metric-row">
      <div class="metric-row-top">
        <span class="name">${escapeHtml(name)}</span>
        <strong class="metric-value ${escapeHtml(tone)}">${escapeHtml(label)}</strong>
      </div>
      ${hasBar ? `<div class="bar"><span class="${escapeHtml(tone)}" style="width:${width}%"></span></div>` : ""}
      ${sub ? `<span class="metric-sub">${escapeHtml(sub)}</span>` : ""}
    </div>`;
}

function valueRowHtml(name, value, sub = "") {
  return `
    <div class="metric-row">
      <div class="metric-row-top">
        <span class="name">${escapeHtml(name)}</span>
        <strong class="metric-value">${escapeHtml(value ?? "--")}</strong>
      </div>
      ${sub ? `<span class="metric-sub">${escapeHtml(sub)}</span>` : ""}
    </div>`;
}

function renderMetrics(data) {
  const system  = data.system  || {};
  const process = data.process || {};
  const gpu     = data.gpu     || {};

  $("#system-metrics").innerHTML = [
    metricRowHtml("CPU total",      system.cpu,  { sub: "núcleos del sistema" }),
    metricRowHtml("Memoria",        system.ram,  { sub: "RAM física" }),
    metricRowHtml("Swap",           system.swap, { sub: "memoria de intercambio" }),
    metricRowHtml("Disco",          system.disk, { sub: "almacenamiento principal" }),
    valueRowHtml("Lectura disco",   system.diskRead?.label,  "i/o de lectura"),
    valueRowHtml("Escritura disco", system.diskWrite?.label, "i/o de escritura"),
    valueRowHtml("Red bajada",      system.netDown?.label,   "tráfico entrante"),
    valueRowHtml("Red subida",      system.netUp?.label,     "tráfico saliente"),
  ].join("");

  const gpuRows = gpu.available
    ? [
        metricRowHtml("GPU",     gpu.util, { sub: gpu.name || "" }),
        metricRowHtml("VRAM",    gpu.vram, { color: "purple", sub: "memoria de vídeo" }),
        metricRowHtml("Encoder", { percent: gpu.encoder?.percent, label: gpu.encoder?.label }, { color: "ok",   sub: "NVENC" }),
        metricRowHtml("Decoder", { percent: gpu.decoder?.percent, label: gpu.decoder?.label }, { color: "info", sub: "NVDEC" }),
        valueRowHtml("GPU temp",  gpu.temp?.label, "temperatura"),
        valueRowHtml("GPU power", gpu.power,       "consumo"),
      ]
    : [valueRowHtml("GPU", gpu.label || "N/A", gpu.name || "No disponible")];

  $("#server-metrics").innerHTML = [
    metricRowHtml("CPU del proceso",     process.cpu  || { percent: 0, label: process.label || "No corre" }, { color: "info", sub: process.pid ? `PID ${process.pid}` : "" }),
    metricRowHtml("Memoria del proceso", process.ram  || { percent: 0, label: "--" },                        { color: "info", sub: "memoria RSS" }),
    valueRowHtml("Lectura disco",        process.diskRead?.label  || "--", "i/o del proceso"),
    valueRowHtml("Escritura disco",      process.diskWrite?.label || "--", "remux temporal"),
    valueRowHtml("Uptime",               process.uptime,   "proceso activo"),
    valueRowHtml("Threads",              process.threads != null ? String(process.threads) : "--", "hilos activos"),
    valueRowHtml("Handles",              process.handles != null ? String(process.handles) : "N/A", "manejadores"),
    ...gpuRows,
  ].join("");
}

function renderStatus(data) {
  const config   = data.config   || {};
  const server   = data.server   || {};
  const jellyfin = data.jellyfin || {};
  const online   = !!jellyfin.online;
  const alerts   = data.alerts   || [];

  // Health chips
  const chips = [
    { label: "Servidor",   value: online ? "Online" : "Offline",                                   color: online ? "var(--teal)" : "var(--red)" },
    { label: "Transcoder", value: (jellyfin.counts?.transcoding || 0) > 0 ? "Activo" : "Inactivo", color: (jellyfin.counts?.transcoding || 0) > 0 ? "var(--teal)" : "var(--muted)" },
    { label: "Disco",      value: data.system?.disk?.label || "--",                                 color: data.system?.disk?.tone === "danger" ? "var(--red)" : data.system?.disk?.tone === "warn" ? "var(--amber)" : "var(--teal)" },
    { label: "Última OK",  value: data.lastSuccess || "--",                                         color: "var(--muted)" },
  ];
  $("#health-chips").innerHTML = chips
    .map(
      (c) => `
      <div class="health-chip">
        <span class="health-chip-label">${escapeHtml(c.label)}</span>
        <span class="health-chip-value" style="color:${c.color}">
          <span class="dot"></span>${escapeHtml(c.value)}
        </span>
      </div>`,
    )
    .join("");

  // Config list
  const srvName = server.ServerName || jellyfin.serverName || "N/A";
  const srvVer  = server.Version    || jellyfin.version    || "";
  const cfgRows = [
    { label: "URL Jellyfin", value: config.url,                                                sub: "dirección del servidor" },
    { label: "API Key",      value: config.apiKeyConfigured ? "Configurada" : "Falta API key", sub: "autenticación" },
    { label: "Refresh",      value: `${config.refreshMs} ms`,                                 sub: "intervalo de actualización" },
    { label: "Media path",   value: config.mediaPath,                                          sub: "almacenamiento multimedia" },
    { label: "Monitor",      value: `127.0.0.1:${config.monitorPort}`,                        sub: "este servidor" },
    { label: "Servidor",     value: `${srvName}${srvVer ? " · " + srvVer : ""}`,             sub: "nombre y versión" },
  ];
  $("#config-list").innerHTML = cfgRows
    .map(
      ({ label, value, sub }) => `
      <div class="kv-row">
        <div>
          <div class="kv-key">${escapeHtml(label)}</div>
          ${sub ? `<div class="kv-sub">${escapeHtml(sub)}</div>` : ""}
        </div>
        <strong class="kv-value">${escapeHtml(value ?? "--")}</strong>
      </div>`,
    )
    .join("");

  const setupUrl = $("#setup-url");
  if (setupUrl && document.activeElement !== setupUrl && !setupUrl.value) {
    setupUrl.value = config.url || "";
  }

  // Alerts
  $("#alerts-list").innerHTML = alerts.length
    ? alerts
        .map(
          (alert) =>
            `<div class="alert-item"><span class="alert-dot"></span><span class="alert-msg">${escapeHtml(alert)}</span></div>`,
        )
        .join("")
    : `<div class="alert-item ok"><span class="alert-dot"></span><span class="alert-msg">Sin alertas</span></div>`;

  // Events
  const events = data.events || [];
  const eventSourceColor = (src) =>
    src === "Sesión" ? "var(--teal)" : src === "GPU" ? "var(--amber)" : "var(--red)";
  $("#events-list").innerHTML = events.length
    ? events
        .map(
          (ev) => `
          <div class="event-item">
            <span class="event-time">${escapeHtml(ev.time)}</span>
            <span class="event-source" style="color:${eventSourceColor(ev.source)}">${escapeHtml(ev.source || "")}</span>
            <span class="event-message">${escapeHtml(ev.message)}</span>
          </div>`,
        )
        .join("")
    : `<div class="event-item"><span class="event-message">Sin eventos recientes.</span></div>`;
}

function setSetupMessage(text, tone = "muted") {
  const el = $("#setup-message");
  if (!el) return;
  el.textContent = text;
  el.className = `setup-message ${tone}`;
}

function renderFetchError(error) {
  document.title = "[OFFLINE] Jellyfin Monitor";
  const pill = $("#server-pill");
  pill.className = "pill warn";
  $("#pill-label").textContent = "Monitor offline";
  $("#clock").textContent = "--:--:--";

  const dot = $("#sidebar-dot");
  if (dot) dot.className = "status-dot offline";

  $("#summary-cards").innerHTML = `
    <article class="card">
      <span class="label">Error</span>
      <strong class="value" style="color:var(--red)">Sin conexión</strong>
      <span class="sub">${escapeHtml(error.message)}</span>
    </article>`;
}

function buildChartPanels() {
  const el = $("#chart-panels");
  if (!el || el.children.length > 0) return;
  el.innerHTML = Object.entries(charts)
    .map(
      ([key, cfg]) => `
      <div class="chart-panel">
        <div class="chart-panel-head">
          <div>
            <div class="chart-title">${escapeHtml(cfg.title)}</div>
            <div class="chart-sub">${escapeHtml(cfg.sub)}</div>
          </div>
          <span class="chart-current mono" id="${key}-current" style="color:${cfg.color}">--</span>
        </div>
        <canvas data-chart="${key}" role="img" aria-label="${escapeHtml(cfg.title)} — historial"></canvas>
      </div>`,
    )
    .join("");
}

function buildHistoryPanels() {
  const el = $("#history-panels");
  if (!el || el.children.length > 0) return;
  el.innerHTML = Object.entries(historyCharts)
    .map(
      ([key, cfg]) => `
      <div class="history-chart-panel">
        <div class="chart-panel-head">
          <div>
            <div class="chart-title">${escapeHtml(cfg.title)}</div>
            <div class="chart-sub">${escapeHtml(cfg.sub)}</div>
          </div>
          <span class="chart-current mono" id="history-${key}-current" style="color:${cfg.color}">--</span>
        </div>
        <canvas data-history-chart="${key}" role="img" aria-label="${escapeHtml(cfg.title)} - historial"></canvas>
      </div>`,
    )
    .join("");
}

async function fetchHistory() {
  try {
    const res = await fetch(`/api/history?minutes=${state.historyRange}`, { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    state.historyData = await res.json();
    renderHistory(state.historyData);
  } catch (err) {
    renderHistoryError(err);
  }
}

function formatPeak(value, unit = "") {
  const n = Number(value || 0);
  if (unit === " MB") return `${n.toFixed(0)} MB`;
  if (unit === " Mbps") return `${n.toFixed(1)} Mbps`;
  if (unit === "%") return `${n.toFixed(0)}%`;
  if (unit === " C") return `${n.toFixed(0)} C`;
  return String(Math.round(n));
}

function renderHistory(data) {
  buildHistoryPanels();
  $$(".history-range-btn").forEach((btn) => {
    btn.classList.toggle("active", Number(btn.dataset.historyRange) === state.historyRange);
  });
  const exportLink = $("#history-export-link");
  if (exportLink) exportLink.href = `/api/export/csv?minutes=${Math.min(state.historyRange, 1440)}`;
  const exportJsonLink = $("#history-export-json-link");
  if (exportJsonLink) exportJsonLink.href = `/api/export/json?minutes=${Math.min(state.historyRange, 1440)}`;

  const summary = data.summary || {};
  const cards = [
    ["CPU Jellyfin", formatPeak(summary.peakJfCpu, "%"), "pico del proceso"],
    ["Bitrate", formatPeak(summary.peakStreamMbps, " Mbps"), "salida total"],
    ["GPU", formatPeak(summary.peakGpu, "%"), `temp ${formatPeak(summary.peakGpuTemp, " C")}`],
    ["Transcoding", formatPeak(summary.peakTranscoding), "sesiones simultaneas"],
  ];
  $("#history-summary").innerHTML = cards
    .map(([label, value, sub]) => `
      <div class="history-stat">
        <span class="history-stat-label">${escapeHtml(label)}</span>
        <strong class="history-stat-value">${escapeHtml(value)}</strong>
        <span class="history-stat-sub">${escapeHtml(sub)}</span>
      </div>`)
    .join("");

  renderHistoryStats(data.stats);

  Object.entries(historyCharts).forEach(([key, config]) => {
    const canvas = $(`canvas[data-history-chart="${key}"]`);
    if (!canvas) return;
    const values = data.series?.[key] || [];
    drawChart(canvas, values, config);
    const curEl = document.getElementById(`history-${key}-current`);
    if (curEl) {
      curEl.textContent = values.length ? `${values[values.length - 1].toFixed(1)}${config.unit}` : "--";
    }
  });
}

function fmtDuration(seconds) {
  const s = Math.max(0, Math.round(seconds || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (h) return `${h}h ${m}m`;
  if (m) return `${m}m`;
  return `${s}s`;
}

function renderHistoryStats(stats) {
  const el = $("#history-stats");
  if (!el) return;
  if (!stats) {
    el.innerHTML = "";
    return;
  }
  const directPct = Math.max(0, Math.min(100, stats.directPct || 0));
  const rows = (entries) =>
    (entries || []).length
      ? entries
          .map(
            (entry) => `
            <div class="stat-row">
              <span class="stat-name">${escapeHtml(entry.name)}</span>
              <span class="stat-val mono">${escapeHtml(fmtDuration(entry.seconds))}</span>
            </div>`,
          )
          .join("")
      : `<div class="stat-empty">Sin reproducciones aún</div>`;

  el.innerHTML = `
    <article class="panel stats-panel">
      <div class="panel-head-simple">
        Reproducción acumulada
        <span class="stats-since">observado por el monitor · ${fmtDuration(stats.sinceSeconds)}</span>
      </div>
      <div class="stats-grid">
        <div class="stats-col">
          <div class="stats-label">Tiempo reproducido</div>
          <strong class="stats-value mono">${fmtDuration(stats.totalSeconds)}</strong>
          <div class="stats-label">Pico simultáneas</div>
          <strong class="stats-value mono">${Number(stats.maxConcurrent) || 0}</strong>
          <div class="stats-label">Direct Play vs Transcoding</div>
          ${stats.totalSeconds > 0
            ? `<div class="ratio-bar"><span style="width:${directPct}%"></span></div>
               <div class="ratio-legend">
                 <span>${directPct}% direct</span>
                 <span>${100 - directPct}% transcoding</span>
               </div>`
            : `<div class="ratio-bar empty"></div>
               <div class="ratio-legend"><span>Sin reproducciones aún</span></div>`}
        </div>
        <div class="stats-col">
          <div class="stats-label">Top usuarios</div>
          ${rows(stats.topUsers)}
        </div>
        <div class="stats-col">
          <div class="stats-label">Top dispositivos</div>
          ${rows(stats.topDevices)}
        </div>
      </div>
    </article>`;
}

function renderHistoryError(error) {
  buildHistoryPanels();
  $("#history-summary").innerHTML = `
    <div class="history-stat">
      <span class="history-stat-label">Historial</span>
      <strong class="history-stat-value">Sin datos</strong>
      <span class="history-stat-sub">${escapeHtml(error.message)}</span>
    </div>`;
}

function renderCharts(history) {
  Object.entries(charts).forEach(([key, config]) => {
    const canvas = $(`canvas[data-chart="${key}"]`);
    if (!canvas) return;
    const values = history[key] || [];
    drawChart(canvas, values, config);
    const curEl = document.getElementById(`${key}-current`);
    if (curEl && values.length) {
      curEl.textContent = `${values[values.length - 1].toFixed(1)}${config.unit}`;
    }
  });
}

function drawChart(canvas, values, config) {
  const rect = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width  = Math.max(1, Math.floor(rect.width  * dpr));
  canvas.height = Math.max(1, Math.floor(rect.height * dpr));
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  const W = rect.width, H = rect.height;
  const pad = { t: 4, r: 4, b: 4, l: 4 };
  const gW = W - pad.l - pad.r;
  const gH = H - pad.t - pad.b;
  const maxVal = Math.max(...values, config.floorMax || 1);

  ctx.clearRect(0, 0, W, H);

  ctx.strokeStyle = "rgba(255,255,255,0.05)";
  ctx.lineWidth = 1;
  for (let i = 0; i <= 3; i++) {
    const y = pad.t + (gH / 3) * i;
    ctx.beginPath();
    ctx.moveTo(pad.l, y);
    ctx.lineTo(W - pad.r, y);
    ctx.stroke();
  }

  if (values.length < 2) return;

  const xOf = (i) => pad.l + (i / (values.length - 1)) * gW;
  const yOf = (v) => pad.t + gH - (v / maxVal) * gH;

  ctx.strokeStyle = config.color;
  ctx.lineWidth = 1.6;
  ctx.lineJoin = "round";
  ctx.beginPath();
  values.forEach((v, i) => (i === 0 ? ctx.moveTo(xOf(i), yOf(v)) : ctx.lineTo(xOf(i), yOf(v))));
  ctx.stroke();

  const grad = ctx.createLinearGradient(0, pad.t, 0, H - pad.b);
  grad.addColorStop(0, `${config.color}28`);
  grad.addColorStop(1, `${config.color}00`);
  ctx.lineTo(W - pad.r, H - pad.b);
  ctx.lineTo(pad.l,     H - pad.b);
  ctx.closePath();
  ctx.fillStyle = grad;
  ctx.fill();

  // Umbral de alerta: línea punteada ámbar cuando entra en el rango visible.
  if (config.threshold != null && config.threshold <= maxVal) {
    const y = yOf(config.threshold);
    ctx.save();
    ctx.strokeStyle = "rgba(230, 177, 94, 0.55)";
    ctx.setLineDash([4, 4]);
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(pad.l, y);
    ctx.lineTo(W - pad.r, y);
    ctx.stroke();
    ctx.restore();
  }
}

// Marca los datos como viejos si el último tick exitoso supera ~3 intervalos.
function updateStaleness() {
  const note = $("#stale-note");
  if (!note) return;
  const age = Date.now() - state.lastSuccessTs;
  const threshold = Math.max(state.refreshMs * 3, 6000);
  const stale = !state.paused && state.lastSuccessTs > 0 && age > threshold;
  document.body.classList.toggle("stale-data", stale);
  note.hidden = !stale;
  note.textContent = stale ? `hace ${Math.round(age / 1000)}s` : "";
}
setInterval(updateStaleness, 1000);

// Atajos: 1-5 cambia de vista, Espacio pausa, flechas mueven el carrusel.
const viewShortcuts = { 1: "overview", 2: "sessions", 3: "system", 4: "history", 5: "status" };
document.addEventListener("keydown", (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const target = e.target;
  const tag = target?.tagName;
  if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA" || target?.isContentEditable) return;
  if (viewShortcuts[e.key]) {
    setView(viewShortcuts[e.key]);
    return;
  }
  if (e.key === " " && tag !== "BUTTON") {
    e.preventDefault();
    $("#pause-btn").click();
    return;
  }
  if (e.key === "ArrowLeft") $("#carousel-prev").click();
  if (e.key === "ArrowRight") $("#carousel-next").click();
});

$$(".nav-btn").forEach((btn) => btn.addEventListener("click", () => setView(btn.dataset.view)));

$("#pause-btn").addEventListener("click", () => {
  state.paused = !state.paused;
  const btn = $("#pause-btn");
  btn.setAttribute("aria-pressed", String(state.paused));
  btn.setAttribute("aria-label", state.paused ? "Reanudar actualización" : "Pausar actualización");
  btn.querySelector("svg").innerHTML = state.paused
    ? `<polygon points="4,2 13,8 4,14" fill="currentColor"/>`
    : `<rect x="3" y="2" width="4" height="12" rx="1" fill="currentColor"/><rect x="9" y="2" width="4" height="12" rx="1" fill="currentColor"/>`;
  if (!state.paused) fetchMetrics();
});

$("#refresh-select").addEventListener("change", (e) => {
  const ms = parseInt(e.target.value, 10);
  const prev = state.refreshMs;
  state.refreshMs = ms;
  fetch("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refreshMs: ms }),
  }).catch(() => {
    state.refreshMs = prev;
    e.target.value = String(prev);
  });
});

$("#session-method-filter").addEventListener("change", (e) => {
  state.sessionFilters.method = e.target.value;
  rerenderSessionsWithFilters();
});

$("#session-user-filter").addEventListener("change", (e) => {
  state.sessionFilters.user = e.target.value;
  rerenderSessionsWithFilters();
});

$("#session-device-filter").addEventListener("change", (e) => {
  state.sessionFilters.device = e.target.value;
  rerenderSessionsWithFilters();
});

$("#session-search").addEventListener("input", (e) => {
  state.sessionFilters.query = e.target.value;
  rerenderSessionsWithFilters();
});

$("#session-reset-filters").addEventListener("click", () => {
  state.sessionFilters = { method: "all", user: "all", device: "all", query: "" };
  rerenderSessionsWithFilters();
});

$("#setup-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const submit = $("#setup-submit");
  const urlInput = $("#setup-url");
  const keyInput = $("#setup-api-key");
  const jellyfinUrl = urlInput.value.trim();
  const apiKey = keyInput.value.trim();

  submit.disabled = true;
  setSetupMessage("Probando conexión...", "muted");
  try {
    const res = await fetch("/api/setup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ jellyfinUrl, apiKey }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    keyInput.value = "";
    setSetupMessage(`Conectado a ${data.serverName} ${data.version}`, "ok");
    await fetchMetrics();
  } catch (err) {
    setSetupMessage(`No se pudo guardar: ${err.message}`, "danger");
  } finally {
    submit.disabled = false;
  }
});

$$(".history-range-btn").forEach((btn) => btn.addEventListener("click", () => {
  state.historyRange = Number(btn.dataset.historyRange || 15);
  fetchHistory();
}));

$("#carousel-prev").addEventListener("click", () => {
  if (state.featuredIndex > 0) {
    state.featuredIndex--;
    renderFeatured();
  }
});
$("#carousel-next").addEventListener("click", () => {
  if (state.featuredIndex < state.lastSessions.length - 1) {
    state.featuredIndex++;
    renderFeatured();
  }
});

window.addEventListener("resize", () => {
  fetch("/api/metrics", { cache: "no-store" })
    .then((r) => r.json())
    .then((data) => renderCharts(data.history || {}))
    .catch(() => {});
});

// Modo kiosco: ?kiosk=1 oculta la navegación para monitores dedicados.
if (new URLSearchParams(location.search).get("kiosk") === "1") {
  document.body.classList.add("kiosk");
}

renderSkeletons();
buildChartPanels();
buildHistoryPanels();
setView("overview");
fetchMetrics();
