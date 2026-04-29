// Arena — head-to-head AI games with leaderboard + user-defined challenges

const $ = (q, r = document) => r.querySelector(q);
const $$ = (q, r = document) => Array.from(r.querySelectorAll(q));

const state = {
  meta: null,
  games: [],
  selectedGame: null,
  selectedBrains: new Set(),
  difficulty: "medium",
  source: "builtin",       // "builtin" | "mix" | "user"
  customMode: false,       // true when "Custom (one-shot)" tile is picked
  bank: [],                // user_challenges from server
  currentChallenge: null,
  responseRefs: {},
  abortController: null,
};

function toast(msg, type = "") {
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = msg;
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 3500);
}

function escapeHtml(s) {
  return (s || "").replace(/[<>&"]/g, c =>
    ({"<":"&lt;",">":"&gt;","&":"&amp;","\"":"&quot;"}[c]));
}

function fmtUSD(cents) {
  const usd = cents / 10000;
  if (usd < 0.01) return `${(usd*100).toFixed(2)}¢`;
  if (usd < 1) return `$${usd.toFixed(4)}`;
  return `$${usd.toFixed(2)}`;
}

function renderMarkdown(text) {
  try {
    const raw = marked.parse(text || "", { breaks: true });
    return (window.DOMPurify ? window.DOMPurify.sanitize(raw) : raw);
  } catch {
    return escapeHtml(text);
  }
}

async function boot() {
  const [m, g] = await Promise.all([
    fetch("/api/meta").then(r => r.json()),
    fetch("/api/arena/games").then(r => r.json()),
  ]);
  state.meta = m;
  state.games = g.games || [];
  document.documentElement.setAttribute("data-theme", m.prefs?.theme || "dark");

  if (!m.license?.dev_bypass && m.license?.tier !== "pro") {
    $("#pro-gate").hidden = false;
  }

  renderGames();
  renderBrains();
  loadLeaderboard("");
  loadBank();
  bindEvents();
}

function renderGames() {
  const c = $("#game-grid");
  c.innerHTML = "";
  for (const g of state.games) {
    const card = document.createElement("div");
    card.className = "game-card";
    card.dataset.gameId = g.id;
    card.innerHTML = `
      <div class="name">${escapeHtml(g.label)}</div>
      <div class="desc">${escapeHtml(g.description)}</div>
    `;
    card.onclick = () => selectGame(g.id);
    c.appendChild(card);
  }
  // Add a 4th "Custom" tile for one-shot ad-hoc challenges
  const custom = document.createElement("div");
  custom.className = "game-card";
  custom.dataset.gameId = "__custom";
  custom.innerHTML = `
    <div class="name">＋ Custom</div>
    <div class="desc">Paste your own prompt + accepted answers. One-shot, not saved.</div>
  `;
  custom.onclick = () => openCustomModal();
  c.appendChild(custom);
}

function selectGame(id) {
  state.selectedGame = id;
  state.customMode = false;
  $$("#game-grid .game-card").forEach(c => {
    c.classList.toggle("selected", c.dataset.gameId === id);
  });
  $("#arena-controls").hidden = false;
}

function brainsAvailable() {
  if (!state.meta) return [];
  const out = [];
  for (const p of state.meta.fixed_providers) {
    const status = state.meta.status.fixed[p.id] || {};
    out.push({
      id: p.id,
      label: p.label,
      configured: !!status.configured,
      model: state.meta.prefs.models?.[p.id] || p.default_model,
    });
  }
  for (const s of state.meta.status.custom_slots) {
    out.push({
      id: s.id,
      label: s.label || s.id,
      configured: !!s.configured,
      model: s.model || "(unset)",
    });
  }
  return out;
}

function renderBrains() {
  const c = $("#arena-brain-strip");
  c.innerHTML = "";
  for (const b of brainsAvailable()) {
    const pill = document.createElement("div");
    pill.className = "brain-pill";
    if (!b.configured) pill.classList.add("disabled");
    if (state.selectedBrains.has(b.id)) pill.classList.add("selected");
    pill.innerHTML = `<span class="dot"></span><span>${escapeHtml(b.label)}</span>`;
    pill.title = `${b.label} · ${b.model}${b.configured ? "" : " — no API key"}`;
    pill.onclick = () => {
      if (!b.configured) {
        toast(`${b.label} has no API key — open Settings`, "error");
        return;
      }
      if (state.selectedBrains.has(b.id)) state.selectedBrains.delete(b.id);
      else state.selectedBrains.add(b.id);
      renderBrains();
    };
    c.appendChild(pill);
  }
}

// ---------------------------------------------------------------------------
// Bank
// ---------------------------------------------------------------------------
async function loadBank() {
  const r = await fetch("/api/arena/challenges");
  const data = await r.json();
  state.bank = data.challenges || [];
  const cnt = state.bank.length;
  const cntEl = $("#bank-count");
  if (cntEl) cntEl.textContent = cnt ? `(${cnt})` : "";
}

function openBankModal() {
  $("#bank-modal").hidden = false;
  $("#bank-form").hidden = true;
  renderBankList();
}

function renderBankList() {
  const filter = $("#bank-filter").value;
  const items = filter ? state.bank.filter(b => b.game_type === filter) : state.bank;
  const c = $("#bank-list");
  if (!items.length) {
    c.innerHTML = `<div style="padding:30px;text-align:center;color:var(--text-faint);font-size:13px;">
      No challenges yet. Click <strong>＋ Add challenge</strong> above to create one.
    </div>`;
    return;
  }
  c.innerHTML = "";
  for (const ch of items) {
    const row = document.createElement("div");
    row.className = "bank-row";
    const answers = (ch.accepted_answers || []).slice(0, 3).join(", ");
    const moreCount = Math.max(0, (ch.accepted_answers || []).length - 3);
    row.innerHTML = `
      <div class="type-pill">${escapeHtml(ch.game_type.replace("_", " "))}</div>
      <div class="body">
        <div class="prompt">${escapeHtml(ch.prompt)}</div>
        <div class="meta">${escapeHtml(ch.difficulty || "medium")} · used ${ch.times_used || 0}×</div>
        <div class="answers">${escapeHtml(answers)}${moreCount ? ` · +${moreCount} more` : ""}</div>
      </div>
      <div class="actions">
        <button class="delete-btn" data-id="${ch.id}" title="Delete">×</button>
      </div>
    `;
    row.querySelector(".delete-btn").onclick = () => deleteBankItem(ch.id);
    c.appendChild(row);
  }
}

function openBankForm() {
  $("#bank-form").hidden = false;
  $("#bank-prompt").value = "";
  $("#bank-answers").value = "";
  $("#bank-type").value = "riddle";
  $("#bank-difficulty").value = "medium";
  $("#bank-prompt").focus();
}

async function saveBankItem() {
  const payload = {
    game_type: $("#bank-type").value,
    prompt: $("#bank-prompt").value.trim(),
    accepted_answers: $("#bank-answers").value.split("\n")
      .map(s => s.trim()).filter(Boolean),
    difficulty: $("#bank-difficulty").value,
  };
  if (!payload.prompt) { toast("Prompt is required", "error"); return; }
  if (!payload.accepted_answers.length) {
    toast("At least one accepted answer is required", "error");
    return;
  }
  try {
    const r = await fetch("/api/arena/challenges", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await r.json();
    if (!r.ok) {
      toast(data.detail || "Save failed", "error");
      return;
    }
    state.bank = data.challenges || state.bank;
    toast("Saved");
    $("#bank-form").hidden = true;
    renderBankList();
    loadBank();  // refresh count
  } catch (e) {
    toast(`Save failed: ${e.message}`, "error");
  }
}

async function deleteBankItem(id) {
  if (!confirm("Delete this challenge?")) return;
  const r = await fetch(`/api/arena/challenges/${id}`, { method: "DELETE" });
  const data = await r.json();
  if (!r.ok) { toast(data.detail || "Delete failed", "error"); return; }
  state.bank = data.challenges || [];
  toast("Deleted");
  renderBankList();
  loadBank();
}

// ---------------------------------------------------------------------------
// Custom one-shot
// ---------------------------------------------------------------------------
function openCustomModal() {
  $$("#game-grid .game-card").forEach(c => {
    c.classList.toggle("selected", c.dataset.gameId === "__custom");
  });
  $("#custom-modal").hidden = false;
  $("#custom-prompt").value = "";
  $("#custom-answers").value = "";
  $("#custom-type").value = "riddle";
  $("#custom-prompt").focus();
}

async function runCustomRound() {
  const adHoc = {
    game_type: $("#custom-type").value,
    prompt: $("#custom-prompt").value.trim(),
    accepted_answers: $("#custom-answers").value.split("\n")
      .map(s => s.trim()).filter(Boolean),
    difficulty: "medium",
  };
  if (!adHoc.prompt) { toast("Prompt required", "error"); return; }
  if (!adHoc.accepted_answers.length) {
    toast("At least one accepted answer required", "error");
    return;
  }
  if (state.selectedBrains.size < 1) {
    toast("Pick at least one brain", "error"); return;
  }
  $("#custom-modal").hidden = true;
  await runRound({ adHoc });
}

// ---------------------------------------------------------------------------
// Round
// ---------------------------------------------------------------------------
async function startRound() {
  if (!state.selectedGame) { toast("Pick a game first", "error"); return; }
  if (state.selectedBrains.size < 1) {
    toast("Pick at least one competitor", "error"); return;
  }
  await runRound({});
}

async function runRound({ adHoc = null }) {
  const playBtn = $("#play-btn");
  playBtn.disabled = true; playBtn.textContent = "Loading…";

  $("#round-section").hidden = false;
  $("#round-result").hidden = true;
  $("#challenge-prompt").innerHTML = "";
  $("#arena-responses").innerHTML = "";
  state.responseRefs = {};

  state.abortController = new AbortController();
  try {
    const body = {
      game_type: adHoc ? adHoc.game_type : state.selectedGame,
      difficulty: $("#difficulty-select").value,
      brains: [...state.selectedBrains],
      source: state.source,
    };
    if (adHoc) body.ad_hoc = adHoc;

    const resp = await fetch("/api/arena/play", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
      signal: state.abortController.signal,
    });
    if (!resp.ok) {
      const txt = await resp.text();
      throw new Error(`${resp.status}: ${txt.slice(0, 200)}`);
    }
    await consumeSSE(resp.body);
  } catch (e) {
    if (e.name !== "AbortError") {
      toast(`Failed: ${e.message}`, "error");
    }
  } finally {
    playBtn.disabled = false; playBtn.textContent = "Start round →";
    state.abortController = null;
    loadLeaderboard($(".lb-tabs button.active")?.dataset.game || "");
  }
}

async function consumeSSE(stream) {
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
      try { handleEvent(JSON.parse(data)); }
      catch (e) { console.error("SSE parse error:", e, data.slice(0, 200)); }
    }
  }
}

function handleEvent(ev) {
  switch (ev.type) {
    case "challenge":
      state.currentChallenge = ev;
      $("#challenge-prompt").innerHTML = `
        <span class="difficulty">${escapeHtml(ev.game_type)} · ${escapeHtml(ev.difficulty)}</span>
        ${escapeHtml(ev.prompt)}
      `;
      const grid = $("#arena-responses");
      grid.innerHTML = "";
      for (const b of ev.brains) {
        const box = document.createElement("div");
        box.className = "response";
        box.innerHTML = `
          <div class="header">
            <span class="label">${escapeHtml(b.label)}</span>
            <span class="model">${escapeHtml(b.model)}</span>
            <span class="status">streaming…</span>
          </div>
          <div class="body"></div>
        `;
        grid.appendChild(box);
        state.responseRefs[b.id] = {
          el: box, body: box.querySelector(".body"),
          header: box.querySelector(".header"),
          status: box.querySelector(".status"),
          raw: "",
        };
      }
      break;

    case "chunk": {
      const ref = state.responseRefs[ev.brain_id];
      if (!ref) break;
      ref.raw += ev.text;
      ref.body.innerHTML = renderMarkdown(ref.raw);
      break;
    }

    case "done": {
      const ref = state.responseRefs[ev.brain_id];
      if (ref) ref.status.textContent = `${(ev.elapsed_ms/1000).toFixed(2)}s`;
      break;
    }

    case "cost": {
      const ref = state.responseRefs[ev.brain_id];
      if (!ref) break;
      const cb = document.createElement("span");
      cb.className = "cost-badge";
      cb.textContent = fmtUSD(ev.cost_cents);
      ref.header.insertBefore(cb, ref.status);
      break;
    }

    case "error": {
      const ref = state.responseRefs[ev.brain_id];
      if (ref) {
        ref.el.classList.add("error");
        ref.status.textContent = "error";
        ref.body.innerHTML = `<strong>Error:</strong> ${escapeHtml(ev.message)}`;
      }
      break;
    }

    case "round_complete":
      renderRoundResult(ev);
      break;

    case "final": break;
    default: console.log("unhandled arena event", ev);
  }
}

function renderRoundResult(ev) {
  const wrap = $("#round-result");
  wrap.hidden = false;

  const winner = ev.results.find(r => r.rank === 1);
  const winnerHtml = winner
    ? `<div class="winner-banner"><span class="label">Winner</span>${escapeHtml(winner.label)} <span style="color:var(--text-dim);font-size:13px;">— ${escapeHtml(winner.answer || '(no answer)')}</span></div>`
    : `<div class="winner-banner" style="color:var(--red);">No correct answers this round.</div>`;

  const expectedHtml = ev.expected?.length
    ? `<div class="expected">Accepted answers: ${ev.expected.map(e => `<code>${escapeHtml(e)}</code>`).join(", ")}</div>`
    : "";

  const ranks = ev.results.map(r => `
    <div class="rank-row ${r.correct ? 'correct' : 'incorrect'}">
      <div class="rank-num ${r.rank === 1 ? 'first' : ''}">#${r.rank}</div>
      <div class="info">
        <div class="label">${escapeHtml(r.label)} <span style="color:var(--text-faint);font-family:var(--mono);font-size:11px;margin-left:6px;">${escapeHtml(r.model)}</span></div>
        <div class="answer">${escapeHtml((r.answer || '').slice(0, 100) || '(no answer)')}</div>
      </div>
      <div class="stats">
        <div class="score">${r.score}</div>
        <div>${(r.elapsed_ms/1000).toFixed(2)}s · ${fmtUSD(r.cost_cents || 0)}</div>
      </div>
    </div>
  `).join("");

  wrap.innerHTML = `
    ${winnerHtml}
    ${expectedHtml}
    <div class="rank-list">${ranks}</div>
  `;
}

// ---------------------------------------------------------------------------
// Leaderboard
// ---------------------------------------------------------------------------
async function loadLeaderboard(gameType) {
  const url = "/api/arena/leaderboard" + (gameType ? `?game_type=${encodeURIComponent(gameType)}` : "");
  const r = await fetch(url);
  const data = await r.json();
  renderLeaderboard(data.leaderboard || []);
}

function renderLeaderboard(rows) {
  const c = $("#leaderboard");
  if (!rows.length) {
    c.innerHTML = `<div class="empty">No rounds played yet. Run one above to seed the leaderboard.</div>`;
    return;
  }
  let html = `
    <div class="lb-row head">
      <div class="position">#</div>
      <div class="name">Brain</div>
      <div class="num">Wins</div>
      <div class="num">Rounds</div>
      <div class="num">Correct</div>
      <div class="num">Avg ms</div>
    </div>
  `;
  rows.forEach((r, i) => {
    const pos = i === 0 ? "first" : i === 1 ? "second" : i === 2 ? "third" : "";
    const acc = r.rounds > 0 ? Math.round((r.correct_count / r.rounds) * 100) : 0;
    html += `
      <div class="lb-row">
        <div class="position ${pos}">${i + 1}</div>
        <div class="name">${escapeHtml(r.label || r.brain_id)}<span class="model">${escapeHtml(r.model || "")}</span></div>
        <div class="num wins">${r.wins || 0}</div>
        <div class="num">${r.rounds || 0}</div>
        <div class="num">${acc}%</div>
        <div class="num">${Math.round(r.avg_ms || 0)}</div>
      </div>
    `;
  });
  c.innerHTML = html;
}

// ---------------------------------------------------------------------------
// Wiring
// ---------------------------------------------------------------------------
function bindEvents() {
  $("#play-btn").onclick = startRound;
  $("#difficulty-select").onchange = (e) => state.difficulty = e.target.value;

  $$("#lb-tabs button").forEach(btn => {
    btn.onclick = () => {
      $$("#lb-tabs button").forEach(b => b.classList.toggle("active", b === btn));
      loadLeaderboard(btn.dataset.game);
    };
  });

  // Source toggle
  $$("#source-toggle button").forEach(btn => {
    btn.onclick = () => {
      $$("#source-toggle button").forEach(b => b.classList.toggle("active", b === btn));
      state.source = btn.dataset.src;
    };
  });

  // Bank
  $("#open-bank-btn").onclick = openBankModal;
  $("#bank-add-new").onclick = openBankForm;
  $("#bank-cancel").onclick = () => $("#bank-form").hidden = true;
  $("#bank-save").onclick = saveBankItem;
  $("#bank-filter").onchange = renderBankList;

  // Custom one-shot
  $("#custom-run").onclick = runCustomRound;

  // Generic close handlers
  document.body.addEventListener("click", e => {
    if (e.target.matches("[data-close]")) {
      e.target.closest(".modal").hidden = true;
    }
  });
  document.addEventListener("keydown", e => {
    if (e.key === "Escape") $$(".modal:not([hidden])").forEach(m => m.hidden = true);
  });
}

document.addEventListener("DOMContentLoaded", boot);
