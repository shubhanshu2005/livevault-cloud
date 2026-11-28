"use strict";

const state = {
  library: [],
  status: null,
  query: "",
  filter: "all",
};

const $ = (selector) => document.querySelector(selector);
const grid = $("#library-grid");
const channelGrid = $("#channel-grid");
const empty = $("#empty");

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function humanBytes(bytes) {
  const value = Number(bytes) || 0;
  if (value >= 1099511627776) return `${(value / 1099511627776).toFixed(2)} TB`;
  if (value >= 1073741824) return `${(value / 1073741824).toFixed(2)} GB`;
  if (value >= 1048576) return `${(value / 1048576).toFixed(1)} MB`;
  if (value >= 1024) return `${(value / 1024).toFixed(0)} KB`;
  return `${value} B`;
}

function humanTime(value) {
  if (!value) return "unknown";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString(undefined, {
    month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
  });
}

function relativeTime(value) {
  if (!value) return "never";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  const seconds = Math.max(0, Math.floor((Date.now() - date.getTime()) / 1000));
  if (seconds < 60) return `${seconds}s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ago`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ago`;
  return `${Math.floor(seconds / 86400)}d ago`;
}

function channelFromName(name) {
  const parts = String(name || "").split("_");
  return parts.length > 1 ? parts[1] : "stream";
}

function platformFromName(name) {
  const lower = String(name || "").toLowerCase();
  if (lower.includes("youtube")) return "youtube";
  if (lower.includes("lordkaos") || lower.includes("ujx")) return "youtube";
  return "kick";
}

function platformFromChannel(channel) {
  return String(channel || "").toLowerCase().includes("youtube") ? "youtube" : "kick";
}

function showError(message) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.add("show");
  setTimeout(() => toast.classList.remove("show"), 7000);
}

async function fetchJson(path) {
  const response = await fetch(`${path}?v=${Date.now()}`, { cache: "no-store" });
  if (!response.ok) throw new Error(`${path} returned ${response.status}`);
  return response.json();
}

function renderSummary() {
  const status = state.status;
  const library = state.library;
  const total = library.reduce((sum, item) => sum + (Number(item.size) || 0), 0);
  const recorded = status?.summary?.recorded ?? 0;
  const channels = status?.channels?.length ?? 0;

  $("#video-count").textContent = String(library.length);
  $("#recorded-count").textContent = String(recorded);
  $("#channel-count").textContent = String(channels);
  $("#storage-total").textContent = humanBytes(total);
  $("#last-update").textContent = relativeTime(status?.generated_at);
  $("#status-note").textContent = status?.generated_at
    ? `Last GitHub check ${relativeTime(status.generated_at)} · ${status.summary?.recorded ?? 0} recorded · ${status.summary?.offline ?? 0} offline`
    : "Runner data not published yet.";
  $("#runner-state").textContent = status?.generated_at ? "Runner active" : "Waiting for first run";
}

function renderChannels() {
  const channels = state.status?.channels ?? [];
  if (!channels.length) {
    channelGrid.innerHTML = `<div class="empty">No channels published yet.</div>`;
    return;
  }

  channelGrid.innerHTML = channels.map((channel) => {
    const status = String(channel.status || "offline");
    const label = status === "uploaded" ? "recorded"
      : status === "error" ? "error"
      : status;
    const detail = channel.detail ? `<span class="channel-platform">${escapeHtml(channel.detail)}</span>` : "";
    return `
      <article class="channel">
        <div>
          <div class="channel-name">${escapeHtml(channel.name)}</div>
          <div class="channel-platform">${escapeHtml(channel.platform || "")} ${detail}</div>
        </div>
        <span class="pill ${escapeHtml(label)}">${escapeHtml(label)}</span>
      </article>`;
  }).join("");
}

function visibleLibrary() {
  const query = state.query.trim().toLowerCase();
  const today = new Date().toISOString().slice(0, 10);

  return state.library.filter((item) => {
    const haystack = `${item.name} ${item.path} ${channelFromName(item.name)}`.toLowerCase();
    if (query && !haystack.includes(query)) return false;
    if (state.filter === "today") return String(item.modified || "").startsWith(today);
    if (state.filter === "youtube") return platformFromName(item.name) === "youtube";
    if (state.filter === "kick") return !platformFromName(item.name).includes("youtube");
    return true;
  });
}

function renderLibrary() {
  const items = visibleLibrary();
  empty.hidden = items.length !== 0;
  grid.hidden = items.length === 0;

  grid.innerHTML = items.map((item) => {
    const channel = channelFromName(item.name);
    const platform = platformFromChannel(channel);
    const link = item.url || "#";
    const download = item.download || link;
    return `
      <article class="card">
        <div class="thumb">
          <span class="file-badge">MP4 · ${escapeHtml(platform.toUpperCase())}</span>
          <span class="play">▶</span>
        </div>
        <div class="card-body">
          <h3>${escapeHtml(item.name.replace(/\.mp4$/i, ""))}</h3>
          <p class="meta">
            <span>${escapeHtml(channel)}</span>
            <span>${humanBytes(item.size)}</span>
            <span>${humanTime(item.modified)}</span>
          </p>
          <div class="actions">
            <a class="mini primary" href="${escapeHtml(link)}" target="_blank" rel="noreferrer">Play</a>
            <a class="mini" href="${escapeHtml(download)}" target="_blank" rel="noreferrer">Download</a>
            <a class="mini" href="${escapeHtml(link)}" target="_blank" rel="noreferrer">Drive</a>
          </div>
        </div>
      </article>`;
  }).join("");
}

async function load() {
  try {
    const [library, status] = await Promise.all([
      fetchJson("library.json").catch(() => []),
      fetchJson("status.json").catch(() => null),
    ]);
    state.library = Array.isArray(library) ? library : [];
    state.status = status;
    renderSummary();
    renderChannels();
    renderLibrary();
  } catch (error) {
    showError(`Could not load LiveVault data: ${error.message}`);
  }
}

$("#search").addEventListener("input", (event) => {
  state.query = event.target.value;
  renderLibrary();
});

document.querySelectorAll(".filter").forEach((button) => {
  button.addEventListener("click", () => {
    state.filter = button.dataset.filter;
    document.querySelectorAll(".filter").forEach((item) => item.classList.remove("active"));
    button.classList.add("active");
    renderLibrary();
  });
});

load();
setInterval(load, 5 * 60 * 1000);
