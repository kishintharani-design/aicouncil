// AI Council — main UI controller.

const $ = (q, r = document) => r.querySelector(q);
const $$ = (q, r = document) => Array.from(r.querySelectorAll(q));

const state = {
  meta: null,
  selectedMode: "ask",
  selectedBrains: new Set(),
  roleAssignments: {},    // {brain_id: role_id} for the current query
  attachments: [],        // [{kind, name, mime, data_b64, bytes_size, _previewUrl}]
  history: [],
  currentTurn: null,
  abortController: null,
  currentSessionId: null,
  cost_cents: 0,
  tokens_in: 0,
  tokens_out: 0,
  sessionStartMs: 0,
  rolesNeeded: { defender: false, judge: false, witness: false },
};

const MAX_ATTACHMENTS = 8;
const MAX_IMAGE_BYTES = 8 * 1024 * 1024;
const MAX_DOC_BYTES = 4 * 1024 * 1024;
const IMAGE_MIMES = new Set([
  "image/png", "image/jpeg", "image/jpg", "image/webp", "image/gif",
]);

// ---------------------------------------------------------------------------
// utils
// ---------------------------------------------------------------------------
function toast(msg, type = "") {
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 3500);
}

function fmtUSD(cents) {
  const usd = cents / 10000;
  if (usd < 0.01) return `${(usd*100).toFixed(2)}¢`;
  if (usd < 1) return `$${usd.toFixed(4)}`;
  return `$${usd.toFixed(2)}`;
}

function escapeHtml(s) {
  return (s || "").replace(/[<>&"]/g, c =>
    ({"<":"&lt;",">":"&gt;","&":"&amp;","\"":"&quot;"}[c]));
}

function renderMarkdown(text) {
  try {
    const raw = marked.parse(text || "", { breaks: true });
    // DOMPurify strips javascript: links, on* attrs, <script>, <iframe>, etc.
    // — LLM output is treated as untrusted. Without this, "[click](javascript:alert(1))"
    // in a model's reply would execute when rendered.
    return (window.DOMPurify ? window.DOMPurify.sanitize(raw, {
      ALLOWED_URI_REGEXP: /^(?:https?|mailto|tel|ftp|data:image\/):/i,
    }) : raw);
  } catch {
    return escapeHtml(text);
  }
}

function fmtBytes(n) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n/1024).toFixed(1)} KB`;
  return `${(n/(1024*1024)).toFixed(2)} MB`;
}

function fmtTime(ms) {
  const d = new Date(ms);
  const now = Date.now();
  const diff = now - ms;
  if (diff < 60000) return "just now";
  if (diff < 3600000) return `${Math.floor(diff/60000)}m ago`;
  if (diff < 86400000) return `${Math.floor(diff/3600000)}h ago`;
  if (diff < 604800000) return `${Math.floor(diff/86400000)}d ago`;
  return d.toLocaleDateString();
}

// ---------------------------------------------------------------------------
// Boot
// ---------------------------------------------------------------------------
async function boot() {
  try {
    await loadMeta();
  } catch (e) {
    console.error("loadMeta failed:", e);
    showFatalError(`Failed to load /api/meta: ${e.message}`);
    return;
  }
  // Show onboarding if no key configured
  const anyKey = brainsAvailable().some(b => b.configured);
  if (!anyKey) {
    $("#onboarding").hidden = false;
    return;
  }
  try { bindEvents(); } catch (e) { console.error("bindEvents:", e); }
  try { bindSessionListEvents(); } catch (e) { console.error("bindSessionListEvents:", e); }
  try { await loadSessions(); } catch (e) { console.error("loadSessions:", e); }
  try { await refreshStats(); } catch (e) { console.error("refreshStats:", e); }
}

function showFatalError(msg) {
  const m = $("#main") || document.querySelector(".main") || document.body;
  if (!m) return;
  const div = document.createElement("div");
  div.className = "error-banner";
  div.style = "margin:24px;padding:16px;border:1px solid var(--red);border-radius:8px;background:rgba(255,94,110,0.1);color:var(--red);";
  div.innerHTML = `<strong>App failed to start.</strong><br>${escapeHtml(msg)}<br><br><span style="color:var(--text-dim);font-size:12px;">Try Cmd+Shift+R to hard-reload. Open browser DevTools (Cmd+Opt+J) for full stack trace.</span>`;
  m.prepend(div);
  toast(msg, "error");
}

window.addEventListener("error", e => {
  console.error("Window error:", e.message, e.filename, e.lineno);
  toast(`JS error: ${e.message}`, "error");
});
window.addEventListener("unhandledrejection", e => {
  console.error("Unhandled promise rejection:", e.reason);
  toast(`Promise error: ${e.reason?.message || e.reason}`, "error");
});

async function loadMeta() {
  const r = await fetch("/api/meta");
  state.meta = await r.json();
  document.documentElement.setAttribute("data-theme", state.meta.prefs.theme || "dark");
  state.selectedMode = state.meta.prefs.default_mode || "ask";
  if (state.meta.prefs.selected_brains?.length) {
    state.selectedBrains = new Set(state.meta.prefs.selected_brains);
  } else {
    const cfg = brainsAvailable().filter(b => b.configured).map(b => b.id);
    state.selectedBrains = new Set(cfg);
  }
  // Pre-load saved default role assignments as the starting per-query state
  state.roleAssignments = { ...(state.meta.prefs.default_roles || {}) };
  renderModeMenu();
  updateModeLabel();
  renderBrainRow();
}

function brainsAvailable() {
  if (!state.meta) return [];
  const out = [];
  const profiles = state.meta.profiles || {};
  for (const p of state.meta.fixed_providers) {
    const status = state.meta.status.fixed[p.id] || {};
    const overrideModel = state.meta.prefs.models?.[p.id];
    out.push({
      id: p.id,
      label: p.label,
      configured: !!status.configured,
      model: overrideModel || p.default_model,
      kind: "fixed",
      persona: profiles[p.id] || "",
      role: state.roleAssignments[p.id] || "",
      vision: !!p.vision,
    });
  }
  for (const s of state.meta.status.custom_slots) {
    out.push({
      id: s.id,
      label: s.label || s.id,
      configured: !!s.configured,
      model: s.model || "(unset)",
      kind: "custom",
      persona: profiles[s.id] || "",
      role: state.roleAssignments[s.id] || "",
      vision: !!s.vision,
    });
  }
  return out;
}

function roleLabel(roleId) {
  if (!roleId) return "";
  const r = state.meta.roles?.find(r => r.id === roleId);
  return r ? r.label : roleId;
}

// ---------------------------------------------------------------------------
// Mode picker (dropdown)
// ---------------------------------------------------------------------------
function renderModeMenu() {
  const menu = $("#mode-menu");
  menu.innerHTML = "";
  for (const m of state.meta.modes) {
    const item = document.createElement("div");
    item.className = "item" + (m.id === state.selectedMode ? " active" : "");
    item.dataset.mode = m.id;
    item.innerHTML = `
      <div class="name">${escapeHtml(m.label)}</div>
      <div class="desc">${escapeHtml(m.description)}</div>
    `;
    item.onclick = (e) => {
      e.stopPropagation();
      switchMode(m.id);
      $("#mode-menu").hidden = true;
    };
    menu.appendChild(item);
  }
}

function switchMode(id) {
  state.selectedMode = id;
  if (id !== "discuss") state.history = [];
  updateModeLabel();
  renderModeMenu();
  fetch("/api/prefs", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ updates: { default_mode: id } }),
  });
}

function updateModeLabel() {
  const m = state.meta.modes.find(m => m.id === state.selectedMode);
  $("#mode-label").textContent = m ? m.label : "Ask";
}

function toggleModeMenu(e) {
  e?.stopPropagation();
  const menu = $("#mode-menu");
  menu.hidden = !menu.hidden;
}

// ---------------------------------------------------------------------------
// Brain row
// ---------------------------------------------------------------------------
function renderBrainRow() {
  const row = $("#brain-row");
  row.innerHTML = "";
  const brains = brainsAvailable();
  const visionRelevant = state.attachments.some(a => a.kind === "image");
  for (const b of brains) {
    const pill = document.createElement("div");
    pill.className = "brain-pill";
    if (!b.configured) pill.classList.add("disabled");
    if (state.selectedBrains.has(b.id)) pill.classList.add("selected");
    const roleTxt = b.role ? roleLabel(b.role) : "";
    pill.innerHTML = `
      <span class="dot"></span>
      <span>${escapeHtml(b.label)}</span>
      ${b.persona ? `<span class="persona-tag" title="Persona: ${escapeHtml(b.persona)}">P</span>` : ""}
      ${roleTxt ? `<span class="role-tag" title="Role: ${escapeHtml(roleTxt)}">${escapeHtml(roleTxt.slice(0,3))}</span>` : ""}
      ${(b.vision && visionRelevant) ? `<span class="vision-tag" title="vision-capable">●</span>` : ""}
    `;
    const tip = [`${b.label} · ${b.model}`];
    if (b.persona) tip.push(`Persona: ${b.persona}`);
    if (roleTxt) tip.push(`Role: ${roleTxt}`);
    if (!b.configured) tip.push("(no API key — open Settings)");
    pill.title = tip.join("\n");
    pill.onclick = () => {
      if (!b.configured) {
        toast(`${b.label} has no API key — open Settings`, "error");
        return;
      }
      if (state.selectedBrains.has(b.id)) state.selectedBrains.delete(b.id);
      else state.selectedBrains.add(b.id);
      saveSelectedBrains();
      renderBrainRow();
    };
    row.appendChild(pill);
  }
}

function updateHeroVisibility() {
  const hasFeed = $("#feed").children.length > 0;
  $("#hero").hidden = hasFeed;
}

// ---------------------------------------------------------------------------
// Attachments
// ---------------------------------------------------------------------------
function readFileAsDataURL(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(r.result);
    r.onerror = () => reject(r.error);
    r.readAsDataURL(file);
  });
}

async function addFiles(files) {
  const list = Array.from(files || []);
  if (!list.length) return;
  if (state.attachments.length + list.length > MAX_ATTACHMENTS) {
    toast(`Max ${MAX_ATTACHMENTS} attachments per query`, "error");
    return;
  }
  for (const f of list) {
    const isImage = f.type && (f.type.startsWith("image/") || IMAGE_MIMES.has(f.type));
    const max = isImage ? MAX_IMAGE_BYTES : MAX_DOC_BYTES;
    if (f.size > max) {
      toast(`${f.name} too large (max ${fmtBytes(max)})`, "error");
      continue;
    }
    try {
      const dataURL = await readFileAsDataURL(f);
      const data_b64 = dataURL.split(",", 2)[1] || "";
      const att = {
        kind: isImage ? "image" : "document",
        name: f.name,
        mime: f.type || "",
        data_b64,
        bytes_size: f.size,
        _previewUrl: isImage ? dataURL : null,
      };
      state.attachments.push(att);
    } catch (e) {
      toast(`Failed to read ${f.name}: ${e.message}`, "error");
    }
  }
  renderAttachments();
  renderBrainRow();  // refresh vision indicators
}

function removeAttachment(idx) {
  state.attachments.splice(idx, 1);
  renderAttachments();
  renderBrainRow();
}

function renderAttachments() {
  const row = $("#attachments-row");
  if (!state.attachments.length) {
    row.hidden = true;
    row.innerHTML = "";
    return;
  }
  row.hidden = false;
  row.innerHTML = "";
  state.attachments.forEach((a, idx) => {
    const chip = document.createElement("div");
    chip.className = "attach-chip";
    if (a.kind === "image") {
      chip.innerHTML = `
        <img class="thumb" src="${a._previewUrl}" alt="">
        <div class="info">
          <div class="name">${escapeHtml(a.name)}</div>
          <div class="size">${fmtBytes(a.bytes_size)} · image</div>
        </div>
        <button class="x" title="Remove">×</button>
      `;
    } else {
      const ext = (a.name.split(".").pop() || "").toUpperCase().slice(0, 4);
      chip.innerHTML = `
        <div class="doc-icon">${escapeHtml(ext || "DOC")}</div>
        <div class="info">
          <div class="name">${escapeHtml(a.name)}</div>
          <div class="size">${fmtBytes(a.bytes_size)} · text extracted on send</div>
        </div>
        <button class="x" title="Remove">×</button>
      `;
    }
    chip.querySelector(".x").onclick = () => removeAttachment(idx);
    row.appendChild(chip);
  });
}

function clearAttachments() {
  state.attachments = [];
  renderAttachments();
  renderBrainRow();
}

// ---------------------------------------------------------------------------
// Role assignment modal
// ---------------------------------------------------------------------------
function openRolesModal() {
  if (state.selectedBrains.size === 0) {
    toast("Select at least one brain first", "error");
    return;
  }
  const modal = $("#roles-modal");
  const wrap = $("#roles-assignments");
  wrap.innerHTML = "";
  const brains = brainsAvailable().filter(b => state.selectedBrains.has(b.id));
  for (const b of brains) {
    const row = document.createElement("div");
    row.className = "role-row";
    const currentRole = state.roleAssignments[b.id] || "";
    row.innerHTML = `
      <div class="brain-name">${escapeHtml(b.label)}</div>
      <select data-brain="${escapeHtml(b.id)}">
        <option value="">— No role —</option>
        ${state.meta.roles.map(r =>
          `<option value="${escapeHtml(r.id)}" ${r.id === currentRole ? "selected" : ""}>${escapeHtml(r.label)}</option>`
        ).join("")}
      </select>
      <div class="desc" data-desc-for="${escapeHtml(b.id)}">${escapeHtml(roleDescription(currentRole))}</div>
    `;
    wrap.appendChild(row);
    row.querySelector("select").addEventListener("change", (e) => {
      const desc = $(`[data-desc-for="${b.id}"]`);
      if (desc) desc.textContent = roleDescription(e.target.value);
    });
  }
  // Show role definitions for reference
  const defs = document.createElement("div");
  defs.className = "role-defs";
  defs.innerHTML = `<h4>Role definitions</h4>` +
    state.meta.roles.map(r =>
      `<div class="role-def"><span class="name">${escapeHtml(r.label)}</span><span class="desc">${escapeHtml(r.description || "")}</span></div>`
    ).join("");
  wrap.appendChild(defs);

  $("#roles-default").checked = false;
  modal.hidden = false;
}

function roleDescription(roleId) {
  if (!roleId) return "No role — brain answers normally (with persona if set).";
  const r = state.meta.roles?.find(r => r.id === roleId);
  return r ? (r.description || "") : "";
}

async function applyRolesModal() {
  const newAssignments = {};
  $$("#roles-assignments select[data-brain]").forEach(sel => {
    if (sel.value) newAssignments[sel.dataset.brain] = sel.value;
  });
  state.roleAssignments = newAssignments;
  if ($("#roles-default").checked) {
    await fetch("/api/prefs", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ updates: { default_roles: newAssignments } }),
    });
    state.meta.prefs.default_roles = newAssignments;
    toast("Saved as default roles", "success");
  } else {
    toast(`Roles assigned for this query (${Object.keys(newAssignments).length})`, "success");
  }
  $("#roles-modal").hidden = true;
  renderBrainRow();
}

async function saveSelectedBrains() {
  await fetch("/api/prefs", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ updates: { selected_brains: [...state.selectedBrains] } }),
  });
}

// ---------------------------------------------------------------------------
// Sessions sidebar
// ---------------------------------------------------------------------------
async function loadSessions() {
  const r = await fetch("/api/sessions");
  const data = await r.json();
  renderSessions(data.sessions);
}

function renderSessions(sessions) {
  const c = $("#session-list");
  c.innerHTML = "";
  if (!sessions || sessions.length === 0) {
    c.innerHTML = '<div style="padding:14px;color:var(--text-faint);font-size:12px;text-align:center;">No sessions yet</div>';
    return;
  }
  for (const s of sessions) {
    const div = document.createElement("div");
    div.className = "session-item";
    div.dataset.sessionId = s.id;
    if (s.id === state.currentSessionId) div.classList.add("active");
    const title = s.title || s.last_prompt?.slice(0, 50) || "Untitled";
    div.dataset.fallbackTitle = title;
    div.innerHTML = `
      <div class="title" title="Double-click to rename">${escapeHtml(title)}</div>
      <div class="meta">
        <span>${s.turn_count || 0} turns</span>
        <span>${fmtTime(s.updated_at)}</span>
        ${s.cost_cents ? `<span>${fmtUSD(s.cost_cents)}</span>` : ""}
      </div>
      <div class="session-actions">
        <button class="star-btn ${s.starred ? "active" : ""}" data-act="star" title="${s.starred ? "Unstar" : "Star"}">${s.starred ? "★" : "☆"}</button>
        <button class="delete-btn" data-act="delete" title="Delete">×</button>
      </div>
    `;
    c.appendChild(div);
  }
}

// Event delegation on the static parent — survives re-renders cleanly.
function bindSessionListEvents() {
  const list = $("#session-list");
  if (!list || list.dataset.boundEvents) return;
  list.dataset.boundEvents = "1";

  list.addEventListener("click", (e) => {
    const item = e.target.closest(".session-item");
    if (!item) return;
    const id = parseInt(item.dataset.sessionId, 10);
    if (!id) return;
    const actBtn = e.target.closest("[data-act]");
    if (actBtn) {
      e.stopPropagation();
      const act = actBtn.dataset.act;
      const title = item.dataset.fallbackTitle || "Untitled";
      if (act === "delete") deleteSession(id, title);
      else if (act === "star") {
        const wasStarred = actBtn.classList.contains("active");
        toggleStar(id, !wasStarred);
      }
      return;
    }
    if (e.target.closest(".title-input")) return;  // editing
    loadSession(id);
  });

  list.addEventListener("dblclick", (e) => {
    const titleEl = e.target.closest(".title");
    if (!titleEl) return;
    const item = titleEl.closest(".session-item");
    const id = parseInt(item?.dataset.sessionId, 10);
    if (!id) return;
    e.preventDefault();
    e.stopPropagation();
    const current = item.dataset.fallbackTitle || titleEl.textContent;
    startRename(item, id, current);
  });
}

async function deleteSession(sessionId, title) {
  if (!confirm(`Delete "${title}"? This cannot be undone.`)) return;
  const r = await fetch(`/api/sessions/${sessionId}`, { method: "DELETE" });
  if (!r.ok) { toast("Delete failed", "error"); return; }
  toast("Session deleted");
  if (state.currentSessionId === sessionId) {
    state.currentSessionId = null;
    state.history = [];
    state.cost_cents = 0;
    state.tokens_in = 0;
    state.tokens_out = 0;
    state.currentTurn = null;
    $("#feed").innerHTML = "";
    const hero = $("#hero"); if (hero) hero.hidden = false;
    updateSessionCost();
  }
  await loadSessions();
  refreshStats();
}

async function toggleStar(sessionId, starred) {
  const r = await fetch(`/api/sessions/${sessionId}`, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ starred }),
  });
  if (!r.ok) { toast("Star failed", "error"); return; }
  await loadSessions();
}

function startRename(itemDiv, sessionId, currentTitle) {
  const titleEl = itemDiv.querySelector(".title");
  if (itemDiv.querySelector(".title-input")) return;  // already editing
  const input = document.createElement("input");
  input.className = "title-input";
  input.value = currentTitle;
  input.onkeydown = (e) => {
    if (e.key === "Enter") { e.preventDefault(); finishRename(true); }
    else if (e.key === "Escape") { e.preventDefault(); finishRename(false); }
  };
  let done = false;
  const finishRename = async (save) => {
    if (done) return; done = true;
    const newTitle = input.value.trim();
    input.replaceWith(titleEl);
    if (save && newTitle && newTitle !== currentTitle) {
      const r = await fetch(`/api/sessions/${sessionId}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ title: newTitle }),
      });
      if (!r.ok) { toast("Rename failed", "error"); return; }
      toast("Renamed");
      await loadSessions();
    }
  };
  input.onblur = () => finishRename(true);
  titleEl.replaceWith(input);
  input.focus();
  input.select();
}

async function loadSession(sessionId) {
  const r = await fetch(`/api/sessions/${sessionId}`);
  if (!r.ok) { toast("Session not found", "error"); return; }
  const sess = await r.json();
  state.currentSessionId = sessionId;
  state.history = [];
  $("#feed").innerHTML = "";
  const hero = $("#hero"); if (hero) hero.hidden = true;

  // Reset cost counter and replay turns
  state.cost_cents = 0;
  state.tokens_in = 0;
  state.tokens_out = 0;
  for (const t of sess.turns || []) {
    state.cost_cents += t.cost_cents || 0;
    state.tokens_in += t.tokens_in || 0;
    state.tokens_out += t.tokens_out || 0;
    replayTurn(t);
  }
  updateSessionCost();
  renderSessions((await (await fetch("/api/sessions")).json()).sessions);
}

function replayTurn(t) {
  const ctx = startTurn(t.prompt, t.mode, [], { skipFeedClear: true });
  ctx.session_turn_id = t.id;
  for (const [bid, text] of Object.entries(t.transcripts || {})) {
    const fakeBrain = { id: bid, label: bid, model: "" };
    ctx.brains.push(fakeBrain);
    ensurePhase(ctx, "answers", "Answers");
    const ref = ensureResponse(ctx, bid);
    ref.raw = text;
    ref.body.innerHTML = renderMarkdown(text);
    ref.cursor?.remove();
    ref.statusEl.textContent = "saved";
  }
  if (t.synth) {
    const synthEl = ensureSynth(ctx, "Synthesis");
    synthEl.innerHTML = renderMarkdown(t.synth);
    ctx.synthText = t.synth;
  }
  if (t.tally) renderTally(ctx, t.tally);
  ctx.transcripts = t.transcripts || {};
}

async function refreshStats() {
  try {
    const r = await fetch("/api/stats");
    const stats = await r.json();
    if ($("#stat-sessions")) $("#stat-sessions").textContent = stats.sessions || 0;
    if ($("#stat-cost")) $("#stat-cost").textContent = fmtUSD(stats.cost_cents || 0);
  } catch {}
}

function updateSessionCost() {
  $("#session-cost").textContent = fmtUSD(state.cost_cents);
}

// ---------------------------------------------------------------------------
// Turn rendering
// ---------------------------------------------------------------------------
function startTurn(prompt, mode, brains, opts = {}) {
  if (!opts.skipFeedClear) {
    const hero = $("#hero"); if (hero) hero.hidden = true;
  }
  const turn = document.createElement("div");
  turn.className = "turn";
  turn.dataset.mode = mode;

  const q = document.createElement("div");
  q.className = "turn-question";
  q.textContent = prompt;
  turn.appendChild(q);

  const meta = document.createElement("div");
  meta.className = "turn-meta";
  meta.innerHTML = `<span data-stat="mode">${mode}</span><span data-elapsed></span><span data-cost></span>`;
  turn.appendChild(meta);

  const phasesContainer = document.createElement("div");
  phasesContainer.className = "phases";
  turn.appendChild(phasesContainer);

  const ctx = {
    el: turn,
    metaEl: meta,
    phasesContainer,
    prompt,
    mode,
    brains: [...brains],
    phasePane: null,
    responseGrid: null,
    responseBoxes: {},
    transcripts: {},
    synthText: "",
    synthEl: null,
    tally: null,
    cost_cents: 0,
    tokens_in: 0,
    tokens_out: 0,
    startedAt: Date.now(),
    matches: [],
  };
  $("#feed").prepend(turn);
  state.currentTurn = ctx;
  return ctx;
}

function ensurePhase(ctx, name, label) {
  if (ctx.phasePane?.dataset.name === name) return ctx.phasePane;
  const phase = document.createElement("div");
  phase.className = "phase";
  phase.dataset.name = name;
  phase.innerHTML = `<div class="phase-label">${escapeHtml(label)}</div>`;
  const grid = document.createElement("div");
  grid.className = "responses";
  phase.appendChild(grid);
  ctx.phasesContainer.appendChild(phase);
  ctx.phasePane = phase;
  ctx.responseGrid = grid;
  ctx.responseBoxes = {};
  return phase;
}

function ensureResponse(ctx, brainId) {
  if (ctx.responseBoxes[brainId]) return ctx.responseBoxes[brainId];
  const brain = ctx.brains.find(b => b.id === brainId);
  const box = document.createElement("div");
  box.className = "response";
  const label = brain ? brain.label : brainId;
  const model = brain?.model || "";
  box.innerHTML = `
    <div class="header">
      <span class="label">${escapeHtml(label)}</span>
      <span class="model">${escapeHtml(model)}</span>
      <span class="status">streaming…</span>
    </div>
    <div class="body"></div>
  `;
  ctx.responseGrid?.appendChild(box);
  const ref = {
    el: box, header: box.querySelector(".header"),
    body: box.querySelector(".body"),
    statusEl: box.querySelector(".status"),
    raw: "", cursor: null,
  };
  ref.cursor = document.createElement("span");
  ref.cursor.className = "cursor";
  ref.body.appendChild(ref.cursor);
  ctx.responseBoxes[brainId] = ref;
  return ref;
}

function appendChunk(ctx, brainId, chunk) {
  const ref = ensureResponse(ctx, brainId);
  ref.raw += chunk;
  // Store the brain's current full response (overwrites prior phases — this
  // matches what export expects: latest reply per brain).
  ctx.transcripts[brainId] = ref.raw;
  ref.body.innerHTML = renderMarkdown(ref.raw);
  const cur = document.createElement("span");
  cur.className = "cursor";
  ref.body.appendChild(cur);
  ref.cursor = cur;
}

function finishResponse(ctx, brainId, ev) {
  const ref = ctx.responseBoxes[brainId];
  if (!ref) return;
  ref.cursor?.remove();
  ref.statusEl.textContent = `${(ev.elapsed_ms/1000).toFixed(1)}s`;
  if (ev.cost_cents) {
    const cb = document.createElement("span");
    cb.className = "cost-badge";
    cb.textContent = fmtUSD(ev.cost_cents);
    ref.header.insertBefore(cb, ref.statusEl);
  }
  if (ctx.mode === "vote" || ctx.mode === "witness_stand") {
    const m = ref.raw.match(/(?:VOTE|CLAIM \d+):\s*(YES|NO|UNCERTAIN|SUPPORT|DISPUTE)/i);
    if (m) {
      const v = m[1].toUpperCase();
      const badge = document.createElement("span");
      badge.className = `vote-badge vote-${v}`;
      badge.textContent = v;
      ref.header.insertBefore(badge, ref.statusEl);
    }
  }
}

function failResponse(ctx, brainId, message) {
  const ref = ensureResponse(ctx, brainId);
  ref.cursor?.remove();
  ref.el.classList.add("error");
  ref.statusEl.textContent = "error";
  ref.body.innerHTML = `<strong>Error:</strong> ${escapeHtml(message)}`;
}

function renderTally(ctx, tally) {
  const phase = document.createElement("div");
  phase.className = "phase";
  phase.innerHTML = `<div class="phase-label">Tally</div>`;
  const wrap = document.createElement("div");
  wrap.className = "tally";
  for (const [k, v] of Object.entries(tally)) {
    const b = document.createElement("div");
    b.className = `bucket ${k.toLowerCase()}`;
    b.innerHTML = `<div class="count">${v}</div><div class="label">${escapeHtml(k)}</div>`;
    wrap.appendChild(b);
  }
  phase.appendChild(wrap);
  ctx.phasesContainer.appendChild(phase);
  ctx.tally = tally;
}

function ensureSynth(ctx, label) {
  if (ctx.synthEl) return ctx.synthEl;
  const phase = document.createElement("div");
  phase.className = "phase";
  phase.innerHTML = `<div class="phase-label">${escapeHtml(label)}</div>`;
  const synth = document.createElement("div");
  synth.className = "synthesis";
  synth.innerHTML = `<div class="label">Council Synthesis</div><div class="body"></div>`;
  phase.appendChild(synth);
  ctx.phasesContainer.appendChild(phase);
  ctx.synthEl = synth.querySelector(".body");
  return ctx.synthEl;
}

function renderClaims(ctx, claims) {
  const phase = document.createElement("div");
  phase.className = "phase";
  phase.innerHTML = `<div class="phase-label">Claims under verification</div>`;
  const list = document.createElement("div");
  list.className = "claims-list";
  claims.forEach((c, i) => {
    const div = document.createElement("div");
    div.className = "claim";
    div.innerHTML = `<span class="num">${i+1}.</span>${escapeHtml(c)}`;
    list.appendChild(div);
  });
  phase.appendChild(list);
  ctx.phasesContainer.appendChild(phase);
}

function renderTournamentMatch(ctx, ev) {
  const winnerEl = ctx.responseBoxes[ev.winner];
  const loser = ev.winner === ev.a ? ev.b : ev.a;
  const loserEl = ctx.responseBoxes[loser];
  if (winnerEl) winnerEl.el.classList.add("winner");
  if (loserEl) loserEl.el.classList.add("loser");
  ctx.matches.push(ev);
}

function renderTournamentChampion(ctx, ev) {
  const phase = document.createElement("div");
  phase.className = "phase";
  phase.innerHTML = `<div class="phase-label">Champion</div>`;
  const win = document.createElement("div");
  win.className = "tournament-result";
  win.innerHTML = `
    <div class="crown">♛</div>
    <div class="label">Tournament Winner</div>
    <div class="winner">${escapeHtml(ev.label)}</div>
  `;
  phase.appendChild(win);
  ctx.phasesContainer.appendChild(phase);
}

// ---------------------------------------------------------------------------
// Send / streaming
// ---------------------------------------------------------------------------
async function send() {
  const promptEl = $("#prompt");
  const prompt = promptEl.value.trim();
  if (!prompt) return;
  if (state.selectedBrains.size === 0) {
    toast("Select at least one brain", "error");
    return;
  }
  if (state.selectedBrains.size > 10) {
    toast("Max 10 brains", "error");
    return;
  }
  toggleSending(true);

  const brainsForTurn = brainsAvailable().filter(b => state.selectedBrains.has(b.id));
  const ctx = startTurn(prompt, state.selectedMode, brainsForTurn);

  state.abortController = new AbortController();
  let elapsedTimer = setInterval(() => {
    const el = ctx.metaEl?.querySelector("[data-elapsed]");
    if (el) el.textContent = `${Math.floor((Date.now() - ctx.startedAt)/1000)}s`;
  }, 200);

  try {
    // Filter role assignments to currently-selected brains only
    const activeRoles = {};
    for (const [bid, rid] of Object.entries(state.roleAssignments)) {
      if (state.selectedBrains.has(bid)) activeRoles[bid] = rid;
    }
    // Special roles fall out of role_assignments now: any brain assigned
    // synthesizer / defender / judge / witness role is picked up by the mode.
    const findByRole = (rid) =>
      Object.keys(activeRoles).find(b => activeRoles[b] === rid) || null;
    const body = {
      mode: state.selectedMode, prompt,
      brains: [...state.selectedBrains],
      history: state.history,
      rounds: state.meta.prefs.debate_rounds || 2,
      defender_id: findByRole("defender") || null,
      judge_id: findByRole("judge") || null,
      synth_brain: findByRole("synthesizer") || null,
      role_assignments: activeRoles,
      attachments: state.attachments.map(a => ({
        kind: a.kind, name: a.name, mime: a.mime, data_b64: a.data_b64,
      })),
    };
    const resp = await fetch("/api/council", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: state.abortController.signal,
    });
    if (!resp.ok) {
      const txt = await resp.text();
      throw new Error(`${resp.status}: ${txt.slice(0, 200)}`);
    }
    await consumeSSE(resp.body, ctx);
  } catch (e) {
    if (e.name !== "AbortError") {
      toast(`Failed: ${e.message}`, "error");
    }
  } finally {
    clearInterval(elapsedTimer);
    toggleSending(false);
    promptEl.value = "";
    state.abortController = null;
    if (state.selectedMode === "discuss") {
      state.history.push({ role: "user", content: prompt });
      const firstBrain = brainsForTurn[0];
      const reply = ctx.transcripts[firstBrain?.id];
      if (reply) state.history.push({ role: "assistant", content: reply });
    }
    clearAttachments();
    await persistTurn(ctx);
    refreshStats();
  }
}

function toggleSending(on) {
  $("#send-btn").disabled = on;
  $("#send-btn").textContent = on ? "Sending…" : "Send · ⌘↵";
  $("#stop-btn").hidden = !on;
}

async function consumeSSE(stream, ctx) {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, idx);
      buf = buf.slice(idx + 2);
      const lines = block.split("\n").filter(l => l.startsWith("data:"));
      const data = lines.map(l => l.slice(5).trim()).join("\n");
      if (!data) continue;
      try { handleEvent(ctx, JSON.parse(data)); }
      catch (e) { console.error("SSE parse error:", e, data.slice(0, 200)); }
    }
  }
}

function handleEvent(ctx, ev) {
  switch (ev.type) {
    case "start":
      // Server resolved brains; merge models into our placeholders
      ev.brains?.forEach(b => {
        const existing = ctx.brains.find(x => x.id === b.id);
        if (existing) existing.model = b.model;
        else ctx.brains.push(b);
      });
      if (ev.missing?.length) toast(`${ev.missing.length} brain(s) skipped (missing keys)`);
      break;
    case "phase": ensurePhase(ctx, ev.name, ev.label); break;
    case "chunk": appendChunk(ctx, ev.brain_id, ev.text); break;
    case "cost":
      ctx.cost_cents += ev.cost_cents || 0;
      ctx.tokens_in += ev.tokens_in || 0;
      ctx.tokens_out += ev.tokens_out || 0;
      state.cost_cents += ev.cost_cents || 0;
      state.tokens_in += ev.tokens_in || 0;
      state.tokens_out += ev.tokens_out || 0;
      updateSessionCost();
      const cEl = ctx.metaEl?.querySelector("[data-cost]");
      if (cEl) cEl.textContent = fmtUSD(ctx.cost_cents);
      break;
    case "done": finishResponse(ctx, ev.brain_id, ev); break;
    case "error": failResponse(ctx, ev.brain_id, ev.message); break;
    case "tally": renderTally(ctx, ev.tally); break;
    case "synth": {
      const el = ensureSynth(ctx, "Synthesis");
      ctx.synthText += ev.text;
      el.innerHTML = renderMarkdown(ctx.synthText);
      break;
    }
    case "synth_done": break;
    case "claims": renderClaims(ctx, ev.claims); break;
    case "tournament_match": renderTournamentMatch(ctx, ev); break;
    case "tournament_champion": renderTournamentChampion(ctx, ev); break;
    case "cancelled": toast("Cancelled"); break;
    case "final": break;
    default: console.log("unhandled", ev);
  }
}

async function persistTurn(ctx) {
  if (!ctx || !ctx.prompt) return;
  if (Object.keys(ctx.transcripts).length === 0 && !ctx.synthText) return;
  const brainLabels = Object.fromEntries(ctx.brains.map(b => [b.id, b.label]));
  const r = await fetch("/api/turns", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: state.currentSessionId,
      mode: ctx.mode, prompt: ctx.prompt,
      brain_ids: ctx.brains.map(b => b.id),
      transcripts: ctx.transcripts,
      synth: ctx.synthText || "",
      tally: ctx.tally,
      cost_cents: ctx.cost_cents,
      tokens_in: ctx.tokens_in,
      tokens_out: ctx.tokens_out,
      elapsed_ms: Date.now() - ctx.startedAt,
    }),
  });
  if (r.ok) {
    const j = await r.json();
    state.currentSessionId = j.session_id;
    ctx.brainLabels = brainLabels;
    await loadSessions();
  }
}

function newSession() {
  state.currentSessionId = null;
  state.history = [];
  state.cost_cents = 0;
  state.tokens_in = 0;
  state.tokens_out = 0;
  state.currentTurn = null;
  $("#feed").innerHTML = "";
  const hero = $("#hero"); if (hero) hero.hidden = false;
  updateSessionCost();
  loadSessions();
  $("#prompt").focus();
}

// ---------------------------------------------------------------------------
// Stop
// ---------------------------------------------------------------------------
function stopGeneration() {
  if (state.abortController) {
    state.abortController.abort();
    toast("Stopping…");
  }
}

// ---------------------------------------------------------------------------
// Export
// ---------------------------------------------------------------------------
async function exportLatest() {
  const ctx = state.currentTurn;
  if (!ctx) { toast("Nothing to export yet", "error"); return; }
  const brainLabels = Object.fromEntries(ctx.brains.map(b => [b.id, b.label]));
  const r = await fetch("/api/export", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      mode: ctx.mode, prompt: ctx.prompt,
      brain_labels: brainLabels,
      transcripts: ctx.transcripts,
      synth: ctx.synthText || "",
      tally: ctx.tally,
      cost_cents: ctx.cost_cents,
    }),
  });
  const { markdown } = await r.json();
  const blob = new Blob([markdown], { type: "text/markdown" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  const stamp = new Date().toISOString().slice(0,16).replace(/[:T]/g, "-");
  a.download = `council-${ctx.mode}-${stamp}.md`;
  a.click();
}

// ---------------------------------------------------------------------------
// Templates
// ---------------------------------------------------------------------------
function openTemplates() {
  $("#templates-drawer").hidden = false;
  $("#template-filter").value = "";
  renderTemplateGrid("");
  $("#template-filter").focus();
}

function renderTemplateGrid(filter) {
  const grid = $("#template-grid");
  grid.innerHTML = "";
  const ts = state.meta.templates.filter(t => {
    if (!filter) return true;
    const f = filter.toLowerCase();
    return t.label.toLowerCase().includes(f) || (t.description||"").toLowerCase().includes(f);
  });
  for (const t of ts) {
    const card = document.createElement("div");
    card.className = "template-card";
    card.innerHTML = `
      <div style="display:flex;align-items:center;gap:8px;">
        <span class="icon">${escapeHtml(t.icon || "▸")}</span>
        <span class="name">${escapeHtml(t.label)}</span>
      </div>
      <div class="desc">${escapeHtml(t.description || "")}</div>
      <span class="mode-tag">${escapeHtml(t.mode)}</span>
    `;
    card.onclick = () => useTemplate(t);
    grid.appendChild(card);
  }
}

function useTemplate(tpl) {
  $("#templates-drawer").hidden = true;
  if (!tpl.fields || tpl.fields.length === 0) {
    applyTemplate(tpl, {});
    return;
  }
  $("#template-title").textContent = tpl.label;
  const body = $("#template-fields");
  body.innerHTML = "";
  for (const f of tpl.fields) {
    const wrap = document.createElement("div");
    const isTextarea = f.type === "textarea";
    wrap.innerHTML = `
      <label>${escapeHtml(f.label || f.name)}</label>
      ${isTextarea
        ? `<textarea name="${escapeHtml(f.name)}" rows="4" placeholder="${escapeHtml(f.default || '')}"></textarea>`
        : `<input name="${escapeHtml(f.name)}" type="text" value="${escapeHtml(f.default || '')}">`}
    `;
    body.appendChild(wrap);
  }
  const apply = $("#template-apply");
  apply.onclick = () => {
    const fields = {};
    body.querySelectorAll("[name]").forEach(el => fields[el.name] = el.value);
    $("#template-modal").hidden = true;
    applyTemplate(tpl, fields);
  };
  $("#template-modal").hidden = false;
  body.querySelector("input,textarea")?.focus();
}

function applyTemplate(tpl, fields) {
  let p = tpl.prompt_template || "";
  for (const [k, v] of Object.entries(fields)) {
    p = p.replaceAll(`{${k}}`, v);
  }
  if (tpl.mode && state.meta.modes.find(m => m.id === tpl.mode)) {
    switchMode(tpl.mode);
  }
  $("#prompt").value = p;
  $("#prompt").focus();
}

// ---------------------------------------------------------------------------
// Search
// ---------------------------------------------------------------------------
async function runSessionSearch(q) {
  if (!q.trim()) {
    await loadSessions();
    return;
  }
  const r = await fetch(`/api/search?q=${encodeURIComponent(q)}&limit=50`);
  const data = await r.json();
  const c = $("#session-list");
  c.innerHTML = "";
  if (!data.hits.length) {
    c.innerHTML = '<div style="padding:14px;color:var(--text-faint);font-size:12px;text-align:center;">No matches</div>';
    return;
  }
  for (const h of data.hits) {
    const div = document.createElement("div");
    div.className = "session-item";
    div.innerHTML = `
      <div class="title">${escapeHtml(h.prompt.slice(0,50))}</div>
      <div class="meta"><span>${escapeHtml(h.mode)}</span><span>${fmtTime(h.created_at)}</span></div>
    `;
    div.onclick = () => loadSession(h.session_id);
    c.appendChild(div);
  }
}

// ---------------------------------------------------------------------------
// Command palette
// ---------------------------------------------------------------------------
let paletteRows = [];
let paletteIndex = 0;

function openPalette() {
  $("#palette").hidden = false;
  $("#palette-input").value = "";
  rebuildPalette("");
  $("#palette-input").focus();
}

function closePalette() {
  $("#palette").hidden = true;
}

function rebuildPalette(query) {
  const all = [];
  // Modes
  for (const m of state.meta.modes) {
    all.push({ icon: "▸", group: "MODE", label: `Switch to ${m.label}`,
      run: () => switchMode(m.id) });
  }
  // Templates
  for (const t of state.meta.templates) {
    all.push({ icon: t.icon || "T", group: "TEMPLATE", label: t.label,
      run: () => useTemplate(t) });
  }
  // Brains
  for (const b of brainsAvailable()) {
    if (!b.configured) continue;
    const isOn = state.selectedBrains.has(b.id);
    all.push({ icon: "◉", group: "BRAIN",
      label: `${isOn ? "Deselect" : "Select"} ${b.label}`,
      run: () => {
        if (isOn) state.selectedBrains.delete(b.id);
        else state.selectedBrains.add(b.id);
        saveSelectedBrains(); renderBrainRow(); populateRoleSelects();
      }});
  }
  // Actions
  all.push({ icon: "+", group: "ACTION", label: "New session",
    run: newSession });
  all.push({ icon: "↓", group: "ACTION", label: "Export latest turn",
    run: exportLatest });
  all.push({ icon: "⚑", group: "ACTION", label: "Assign agent roles",
    run: openRolesModal });
  all.push({ icon: "⚔", group: "ACTION", label: "Open Arena (games)",
    run: () => location.href = "/arena" });
  all.push({ icon: "⚙", group: "ACTION", label: "Open Settings",
    run: () => location.href = "/settings" });

  const q = query.toLowerCase();
  paletteRows = all.filter(r => !q || r.label.toLowerCase().includes(q) || r.group.toLowerCase().includes(q));
  paletteIndex = 0;
  renderPalette();
}

function renderPalette() {
  const c = $("#palette-results");
  c.innerHTML = "";
  paletteRows.forEach((r, i) => {
    const row = document.createElement("div");
    row.className = "palette-row" + (i === paletteIndex ? " active" : "");
    row.innerHTML = `
      <span class="icon">${escapeHtml(r.icon)}</span>
      <span class="label">${escapeHtml(r.label)}</span>
      <span class="group">${escapeHtml(r.group)}</span>
    `;
    row.onclick = () => { r.run(); closePalette(); };
    c.appendChild(row);
  });
}

// ---------------------------------------------------------------------------
// Wiring
// ---------------------------------------------------------------------------
function bindEvents() {
  $("#send-btn").onclick = send;
  $("#stop-btn").onclick = stopGeneration;
  $("#export-btn").onclick = exportLatest;
  $("#new-session-btn").onclick = newSession;
  $("#cmd-btn").onclick = openPalette;
  $("#templates-btn").onclick = openTemplates;
  if ($("#roles-btn")) $("#roles-btn").onclick = openRolesModal;
  $("#roles-apply").onclick = applyRolesModal;
  $("#attach-btn").onclick = () => $("#file-input").click();
  $("#file-input").onchange = (e) => addFiles(e.target.files);
  $("#toggle-sidebar").onclick = () => $("#app").classList.toggle("sidebar-collapsed");

  // Mode picker dropdown
  $("#mode-picker").onclick = toggleModeMenu;
  // Close mode menu when clicking outside
  document.addEventListener("click", (e) => {
    const menu = $("#mode-menu");
    if (!menu || menu.hidden) return;
    if (!$("#mode-picker").contains(e.target)) menu.hidden = true;
  });

  // Drag & drop on composer
  const composer = $("#composer");
  let dragDepth = 0;
  composer.addEventListener("dragenter", e => {
    if (!e.dataTransfer?.types?.includes("Files")) return;
    e.preventDefault();
    dragDepth++;
    composer.classList.add("dragging");
  });
  composer.addEventListener("dragleave", e => {
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0) composer.classList.remove("dragging");
  });
  composer.addEventListener("dragover", e => {
    if (e.dataTransfer?.types?.includes("Files")) e.preventDefault();
  });
  composer.addEventListener("drop", e => {
    e.preventDefault();
    dragDepth = 0;
    composer.classList.remove("dragging");
    if (e.dataTransfer?.files?.length) addFiles(e.dataTransfer.files);
  });
  // Pasting an image (Cmd+V) attaches it
  $("#prompt").addEventListener("paste", e => {
    const items = Array.from(e.clipboardData?.items || []);
    const files = items.filter(i => i.kind === "file").map(i => i.getAsFile());
    if (files.length) {
      e.preventDefault();
      addFiles(files);
    }
  });

  $("#prompt").addEventListener("keydown", e => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
      e.preventDefault(); send();
    }
  });

  // Sidebar search
  let searchT = null;
  $("#session-search").addEventListener("input", e => {
    clearTimeout(searchT);
    searchT = setTimeout(() => runSessionSearch(e.target.value), 200);
  });

  // Drawer/modal close
  document.body.addEventListener("click", e => {
    if (e.target.matches("[data-close]")) {
      e.target.closest(".drawer,.modal,.palette").hidden = true;
    }
  });

  // Templates filter
  $("#template-filter").addEventListener("input", e => {
    renderTemplateGrid(e.target.value);
  });

  // Palette navigation
  $("#palette-input").addEventListener("input", e => rebuildPalette(e.target.value));
  $("#palette-input").addEventListener("keydown", e => {
    if (e.key === "ArrowDown") { e.preventDefault();
      paletteIndex = Math.min(paletteRows.length - 1, paletteIndex + 1); renderPalette(); }
    else if (e.key === "ArrowUp") { e.preventDefault();
      paletteIndex = Math.max(0, paletteIndex - 1); renderPalette(); }
    else if (e.key === "Enter") { e.preventDefault();
      const r = paletteRows[paletteIndex];
      if (r) { r.run(); closePalette(); }
    }
  });

  // Global shortcuts
  document.addEventListener("keydown", e => {
    if ((e.metaKey || e.ctrlKey) && e.key === "k") {
      e.preventDefault(); openPalette();
    } else if ((e.metaKey || e.ctrlKey) && e.key === "n") {
      e.preventDefault(); newSession();
    } else if ((e.metaKey || e.ctrlKey) && e.key === "e") {
      e.preventDefault(); exportLatest();
    } else if ((e.metaKey || e.ctrlKey) && e.key === "t") {
      e.preventDefault(); openTemplates();
    } else if (e.key === "Escape") {
      $$(".drawer,.modal,.palette").forEach(el => el.hidden = true);
    }
  });
}

document.addEventListener("DOMContentLoaded", boot);
