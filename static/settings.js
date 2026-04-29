// Settings page — keys, custom slots, brain profiles, roles, prefs.
// New design: tabbed nav, rich provider cards with expandable details.

const $ = (q, r = document) => r.querySelector(q);
const $$ = (q, r = document) => Array.from(r.querySelectorAll(q));

let META = null;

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

function fmtTokens(n) {
  if (!n) return "—";
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${(n / 1_000).toFixed(0)}K`;
  return String(n);
}

async function loadMeta() {
  const r = await fetch("/api/meta");
  META = await r.json();
  document.documentElement.setAttribute("data-theme", META.prefs.theme || "dark");
  renderStats();
  renderFixed();
  renderCustom();
  renderProfiles();
  renderRoles();
  renderPrefs();
  renderLicense();
}

// ---------------------------------------------------------------------------
// Tabs
// ---------------------------------------------------------------------------
function setupTabs() {
  const tabs = $("#settings-tabs");
  tabs.addEventListener("click", e => {
    const btn = e.target.closest("button[data-tab]");
    if (!btn) return;
    const id = btn.dataset.tab;
    $$("#settings-tabs button").forEach(b => b.classList.toggle("active", b === btn));
    $$("[data-tab-panel]").forEach(p => p.hidden = p.dataset.tabPanel !== id);
  });
}

// ---------------------------------------------------------------------------
// Stats
// ---------------------------------------------------------------------------
function renderStats() {
  const stats = META.stats || {};
  const grid = $("#stats-grid");
  grid.innerHTML = `
    <div class="stat-card"><div class="v">${stats.sessions || 0}</div><div class="k">Sessions</div></div>
    <div class="stat-card"><div class="v">${stats.turns || 0}</div><div class="k">Turns</div></div>
    <div class="stat-card"><div class="v">${(stats.tokens_in + stats.tokens_out).toLocaleString()}</div><div class="k">Tokens used</div></div>
    <div class="stat-card"><div class="v">${fmtUSD(stats.cost_cents || 0)}</div><div class="k">Total cost</div></div>
  `;
}

// ---------------------------------------------------------------------------
// Fixed providers (rich cards)
// ---------------------------------------------------------------------------
function renderFixed() {
  const c = $("#fixed-keys");
  c.innerHTML = "";
  for (const p of META.fixed_providers) {
    const status = META.status.fixed[p.id] || {};
    c.appendChild(buildProviderCard(p, status));
  }
}

function buildProviderCard(p, status) {
  const card = document.createElement("div");
  card.className = "provider-card";
  const info = p.info || {};
  const configured = !!status.configured;
  const overrideModel = META.prefs.models?.[p.id];

  const summaryHtml = `
    <div class="provider-summary ${configured ? "configured" : ""}" data-toggle>
      <span class="dot"></span>
      <div class="info">
        <div class="name">
          ${escapeHtml(p.label)}
          <span class="badges">
            ${configured
              ? '<span class="badge live">connected</span>'
              : '<span class="badge no-key">no key</span>'}
            ${p.vision ? '<span class="badge vision">vision</span>' : ""}
          </span>
        </div>
        <div class="meta">
          ${escapeHtml(overrideModel || p.default_model)}
          ${configured ? `· <span class="preview">${escapeHtml(status.preview || "")}</span>` : ""}
        </div>
      </div>
      <span class="caret">▾</span>
    </div>
  `;

  const limits = info.context_tokens || info.max_output_tokens || info.pricing_per_1m;
  const statsRow = !limits ? "" : `
    <div class="provider-stats">
      ${info.context_tokens ? `<div class="provider-stat"><div class="v">${fmtTokens(info.context_tokens)}</div><div class="k">Context</div></div>` : ""}
      ${info.max_output_tokens ? `<div class="provider-stat"><div class="v">${fmtTokens(info.max_output_tokens)}</div><div class="k">Max output</div></div>` : ""}
      ${info.pricing_per_1m ? `<div class="provider-stat"><div class="v">$${info.pricing_per_1m.input}</div><div class="k">$/1M in</div></div>` : ""}
      ${info.pricing_per_1m ? `<div class="provider-stat"><div class="v">$${info.pricing_per_1m.output}</div><div class="k">$/1M out</div></div>` : ""}
      ${info.rpm_free ? `<div class="provider-stat"><div class="v">${info.rpm_free}/min</div><div class="k">Rate limit</div></div>` : ""}
      ${info.language_default ? `<div class="provider-stat"><div class="v">${info.language_default}</div><div class="k">Default lang</div></div>` : ""}
    </div>
  `;

  const gotchaHtml = info.gotcha ? `
    <div class="provider-gotcha">
      <strong>⚠ Gotcha</strong> ${escapeHtml(info.gotcha)}
    </div>
  ` : "";

  const formatHint = info.key_format_hint
    ? `<div class="docs-link">${escapeHtml(info.key_format_hint)}</div>`
    : `<div class="docs-link"><a href="${escapeHtml(p.docs_url || '')}" target="_blank">Get a key →</a></div>`;

  const modelOptions = (p.models || []).map(m =>
    `<option value="${escapeHtml(m)}" ${m === (overrideModel || p.default_model) ? "selected" : ""}>${escapeHtml(m)}</option>`
  ).join("");

  card.innerHTML = `
    ${summaryHtml}
    <div class="provider-body" hidden>
      ${statsRow}
      ${gotchaHtml}
      <div class="model-row">
        <span class="l">Model</span>
        <select data-model>${modelOptions}</select>
      </div>
      ${(p.endpoints && Object.keys(p.endpoints).length > 1) ? `
      <div class="model-row">
        <span class="l">Region</span>
        <select data-region>
          ${Object.keys(p.endpoints).map(r =>
            `<option value="${escapeHtml(r)}" ${r === ((META.prefs.regions||{})[p.id] || p.default_region) ? "selected" : ""}>${escapeHtml(r)} — ${escapeHtml(p.endpoints[r])}</option>`
          ).join("")}
        </select>
      </div>` : ""}
      <div class="provider-key-row">
        <input type="password" placeholder="${configured ? escapeHtml(status.preview || '') : "Paste API key"}" autocomplete="off">
        <button data-act="test" ${configured ? "" : "disabled"} title="Live-ping this provider">Test</button>
        <button class="primary" data-act="save">Save</button>
        ${configured ? '<button class="danger" data-act="clear">Clear</button>' : ""}
      </div>
      <div class="provider-warning" data-warning hidden></div>
      <div class="provider-test-result" data-test-result hidden style="font-size:12.5px;padding:8px 12px;border-radius:8px;"></div>
      ${formatHint}
      <div style="font-size:12px;color:var(--text-faint);">
        <a href="${escapeHtml(info.docs_url || p.docs_url || '')}" target="_blank">Docs →</a>
      </div>
    </div>
  `;

  // Toggle expand
  card.querySelector("[data-toggle]").onclick = () => {
    const expanded = card.classList.toggle("expanded");
    card.querySelector(".provider-body").hidden = !expanded;
  };

  // Model select
  const modelSel = card.querySelector("[data-model]");
  modelSel.onchange = async () => {
    const updates = {
      models: { ...(META.prefs.models || {}), [p.id]: modelSel.value },
    };
    await fetch("/api/prefs", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ updates }),
    });
    META.prefs.models = updates.models;
    toast(`Default model set to ${modelSel.value}`, "success");
    card.querySelector(".meta").innerHTML =
      `${escapeHtml(modelSel.value)}${configured ? ` · <span class="preview">${escapeHtml(status.preview || "")}</span>` : ""}`;
  };

  // Region select (for providers with .cn vs .ai etc.)
  const regionSel = card.querySelector("[data-region]");
  if (regionSel) {
    regionSel.onchange = async () => {
      const updates = {
        regions: { ...(META.prefs.regions || {}), [p.id]: regionSel.value },
      };
      await fetch("/api/prefs", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ updates }),
      });
      META.prefs.regions = updates.regions;
      toast(`${p.label} region: ${regionSel.value}`, "success");
    };
  }

  // Save key
  const input = card.querySelector('input[type="password"]');
  const warning = card.querySelector('[data-warning]');
  card.querySelector('[data-act="save"]').onclick = async () => {
    const key = input.value.trim();
    if (!key) { toast("Enter a key first", "error"); return; }
    const r = await fetch("/api/keys", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ provider_id: p.id, key }),
    });
    if (!r.ok) { toast("Save failed", "error"); return; }
    const result = await r.json();
    if (result.warning) {
      warning.hidden = false;
      warning.textContent = `Warning: ${result.warning}`;
    } else {
      warning.hidden = true;
    }
    toast(`${p.label} key saved`, "success");
    await loadMeta();
  };

  // Clear key
  const clr = card.querySelector('[data-act="clear"]');
  if (clr) clr.onclick = async () => {
    if (!confirm(`Remove ${p.label} key?`)) return;
    await fetch("/api/keys", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ provider_id: p.id, key: "" }),
    });
    toast(`${p.label} cleared`);
    await loadMeta();
  };

  // Test connection
  const testBtn = card.querySelector('[data-act="test"]');
  const result = card.querySelector('[data-test-result]');
  if (testBtn) testBtn.onclick = async () => {
    testBtn.disabled = true;
    testBtn.textContent = "Testing…";
    result.hidden = false;
    result.style.background = "var(--surface-2)";
    result.style.color = "var(--text-dim)";
    result.textContent = "Pinging…";
    const body = { provider_id: p.id };
    if (input.value.trim()) body.key = input.value.trim();
    try {
      const r = await fetch("/api/test-connection", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await r.json();
      if (data.ok) {
        result.style.background = "rgba(74, 222, 128, 0.10)";
        result.style.color = "var(--green)";
        result.textContent = `✓ Connected · ${data.latency_ms}ms · ${data.message || ""}`;
      } else {
        result.style.background = "rgba(255, 107, 129, 0.10)";
        result.style.color = "var(--red)";
        result.textContent = `✗ Failed (${data.latency_ms}ms) — ${data.message || "unknown error"}`;
      }
    } catch (e) {
      result.style.background = "rgba(255, 107, 129, 0.10)";
      result.style.color = "var(--red)";
      result.textContent = `✗ ${e.message}`;
    } finally {
      testBtn.disabled = false;
      testBtn.textContent = "Test";
    }
  };

  return card;
}

// ---------------------------------------------------------------------------
// Custom slots
// ---------------------------------------------------------------------------
function renderCustom() {
  const c = $("#custom-slots");
  c.innerHTML = "";
  for (const slot of META.status.custom_slots) {
    c.appendChild(buildCustomSlotEditor(slot));
  }
  const addBtn = $("#add-custom");
  if (META.status.custom_slots.length >= META.status.max_custom_slots) {
    addBtn.disabled = true;
    addBtn.textContent = `Max ${META.status.max_custom_slots} custom slots reached`;
  } else {
    addBtn.disabled = false;
    addBtn.textContent = "+ Add custom slot";
    addBtn.onclick = addCustomSlot;
  }
}

function nextCustomSlotId() {
  const used = new Set(META.status.custom_slots.map(s => s.id));
  for (let i = 1; i <= META.status.max_custom_slots; i++) {
    const id = `custom_${i}`;
    if (!used.has(id)) return id;
  }
  return null;
}

function addCustomSlot() {
  const id = nextCustomSlotId();
  if (!id) return;
  const placeholder = {
    id, label: "", endpoint_type: "openai", url: "",
    model: "", configured: false, preview: "",
  };
  const editor = buildCustomSlotEditor(placeholder, true);
  $("#custom-slots").appendChild(editor);
  editor.querySelector("input[name=label]").focus();
}

function buildCustomSlotEditor(slot, isNew = false) {
  const wrap = document.createElement("div");
  wrap.className = "custom-slot";
  wrap.innerHTML = `
    <label>Slot</label>
    <div style="grid-column: span 2;font-family:var(--mono);color:var(--text-faint);font-size:12px;">${escapeHtml(slot.id)}</div>

    <label>Label</label>
    <input type="text" name="label" value="${escapeHtml(slot.label || '')}" placeholder="e.g. Claude via Anthropic" style="grid-column: span 2;">

    <label>Endpoint type</label>
    <select name="endpoint_type" style="grid-column: span 2;">
      ${META.endpoint_types.map(t =>
        `<option value="${escapeHtml(t.id)}" ${t.id === slot.endpoint_type ? "selected" : ""}>${escapeHtml(t.label)}</option>`
      ).join("")}
    </select>

    <label>URL</label>
    <input type="text" name="url" value="${escapeHtml(slot.url || '')}" placeholder="https://…" style="grid-column: span 2;">

    <label>Model</label>
    <input type="text" name="model" value="${escapeHtml(slot.model || '')}" placeholder="model id e.g. claude-sonnet-4-5" style="grid-column: span 2;">

    <label>API key</label>
    <input type="password" name="api_key" placeholder="${slot.configured ? escapeHtml(slot.preview) : 'Paste API key'}" autocomplete="off" style="grid-column: span 2;">

    <div class="row-full">
      <span style="color:var(--text-faint);font-size:12px">${slot.configured ? "✓ configured" : "Not configured"}</span>
      <span class="row-spacer"></span>
      ${!isNew ? '<button class="danger" data-act="del">Delete</button>' : ""}
      <button class="primary" data-act="save">Save</button>
    </div>
  `;

  const get = (n) => wrap.querySelector(`[name=${n}]`);
  const updateUrlField = () => {
    const t = META.endpoint_types.find(t => t.id === get("endpoint_type").value);
    get("url").placeholder = t?.url_hint || "https://…";
    get("url").disabled = t && t.url_required === false;
  };
  get("endpoint_type").onchange = updateUrlField;
  updateUrlField();

  wrap.querySelector('[data-act="save"]').onclick = async () => {
    const payload = {
      id: slot.id,
      label: get("label").value.trim() || slot.id,
      endpoint_type: get("endpoint_type").value,
      url: get("url").value.trim(),
      model: get("model").value.trim(),
      api_key: get("api_key").value.trim() || undefined,
    };
    if (!payload.model) { toast("Model is required", "error"); return; }
    if (!payload.api_key && isNew) { toast("API key is required", "error"); return; }
    if (!payload.api_key) delete payload.api_key;
    const r = await fetch("/api/custom_slots", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!r.ok) {
      const j = await r.json().catch(()=>({detail:`HTTP ${r.status}`}));
      toast(`Save failed: ${j.detail}`, "error");
      return;
    }
    toast("Custom slot saved", "success");
    await loadMeta();
  };
  const del = wrap.querySelector('[data-act="del"]');
  if (del) del.onclick = async () => {
    if (!confirm(`Delete ${slot.label || slot.id}?`)) return;
    await fetch(`/api/custom_slots/${slot.id}`, { method: "DELETE" });
    toast("Slot deleted");
    await loadMeta();
  };

  return wrap;
}

// ---------------------------------------------------------------------------
// Profiles (per-brain personas)
// ---------------------------------------------------------------------------
function renderProfiles() {
  const c = $("#profiles");
  c.innerHTML = "";
  const all = [];
  for (const p of META.fixed_providers) {
    if (META.status.fixed[p.id]?.configured) all.push({ id: p.id, label: p.label });
  }
  for (const s of META.status.custom_slots) {
    if (s.configured) all.push({ id: s.id, label: s.label || s.id });
  }
  if (!all.length) {
    c.innerHTML = '<div style="color:var(--text-faint);font-size:13px;padding:12px;background:var(--surface-1);border-radius:10px;">Configure at least one brain in the Brains tab to set personas.</div>';
    return;
  }
  for (const b of all) {
    const row = document.createElement("div");
    row.className = "profile-row";
    const persona = META.profiles[b.id] || "";
    row.innerHTML = `
      <div class="label">${escapeHtml(b.label)}</div>
      <input type="text" value="${escapeHtml(persona)}" placeholder="e.g. Skeptic — assume something is wrong">
      <button class="primary" data-act="save">Save</button>
    `;
    row.querySelector('[data-act="save"]').onclick = async () => {
      const persona = row.querySelector("input").value;
      const r = await fetch("/api/profiles", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ brain_id: b.id, persona }),
      });
      if (!r.ok) { toast("Failed", "error"); return; }
      toast(`${b.label} persona ${persona ? "saved" : "cleared"}`, "success");
      META.profiles = await r.json();
    };
    c.appendChild(row);
  }
  const sg = $("#profile-suggestions");
  if (sg && META.profile_suggestions) {
    sg.innerHTML = META.profile_suggestions
      .map(s => `<div style="padding:3px 0;">• ${escapeHtml(s)}</div>`).join("");
  }
}

// ---------------------------------------------------------------------------
// Roles (built-in + custom)
// ---------------------------------------------------------------------------
function renderRoles() {
  const c = $("#roles-list");
  if (!c) return;
  c.innerHTML = "";
  const builtin = (META.roles || []).filter(r => !(META.user_roles || []).some(u => u.id === r.id));
  const user = META.user_roles || [];

  if (builtin.length) {
    const head = document.createElement("div");
    head.style = "font-size:11px;color:var(--text-faint);text-transform:uppercase;letter-spacing:0.05em;margin:8px 0 6px;font-weight:600;";
    head.textContent = "Built-in";
    c.appendChild(head);
    for (const r of builtin) {
      const row = document.createElement("div");
      row.className = "role-def";
      row.style = "background:var(--surface-1);padding:10px 14px;margin-bottom:4px;border-radius:8px;";
      row.innerHTML = `
        <div><span class="name" style="color:var(--text);font-weight:600;">${escapeHtml(r.label)}</span>
          <span style="color:var(--text-faint);font-family:var(--mono);font-size:11px;margin-left:8px;">${escapeHtml(r.id)}</span></div>
        <div class="desc" style="color:var(--text-dim);font-size:12px;">${escapeHtml(r.description || "")}</div>
      `;
      c.appendChild(row);
    }
  }

  if (user.length) {
    const head = document.createElement("div");
    head.style = "font-size:11px;color:var(--text-faint);text-transform:uppercase;letter-spacing:0.05em;margin:18px 0 6px;font-weight:600;";
    head.textContent = "Custom";
    c.appendChild(head);
    for (const r of user) {
      const row = document.createElement("div");
      row.className = "role-def";
      row.style = "background:var(--surface-1);padding:10px 14px;margin-bottom:4px;border-radius:8px;display:flex;justify-content:space-between;align-items:flex-start;gap:10px;";
      row.innerHTML = `
        <div style="flex:1;">
          <div><span class="name" style="color:var(--text);font-weight:600;">${escapeHtml(r.label)}</span>
            <span style="color:var(--text-faint);font-family:var(--mono);font-size:11px;margin-left:8px;">${escapeHtml(r.id)}</span></div>
          <div class="desc" style="color:var(--text-dim);font-size:12px;">${escapeHtml(r.description || "")}</div>
          <div style="color:var(--text-faint);font-size:11px;margin-top:4px;font-family:var(--mono);max-height:60px;overflow:hidden;">${escapeHtml(r.system_prompt.slice(0, 200))}${r.system_prompt.length > 200 ? "…" : ""}</div>
        </div>
        <button class="danger" data-id="${escapeHtml(r.id)}">Delete</button>
      `;
      row.querySelector("button").onclick = async () => {
        if (!confirm(`Delete role "${r.label}"?`)) return;
        const resp = await fetch(`/api/roles/${r.id}`, { method: "DELETE" });
        if (!resp.ok) { toast("Delete failed", "error"); return; }
        toast(`Role deleted`);
        await loadMeta();
      };
      c.appendChild(row);
    }
  }
}

function setupRoleEditor() {
  const editor = $("#role-editor");
  if (!editor) return;
  const get = (n) => editor.querySelector(`[name=${n}]`);
  $("#add-role").onclick = () => {
    if (META?.license?.tier !== "pro" && !META?.license?.dev_bypass) {
      toast("Custom roles are a Pro feature — see Settings → License", "error");
      return;
    }
    editor.hidden = false;
    ["id", "label", "description", "system_prompt"].forEach(n => get(n).value = "");
    get("id").focus();
  };
  editor.querySelector('[data-act="cancel"]').onclick = () => editor.hidden = true;
  editor.querySelector('[data-act="save"]').onclick = async () => {
    const payload = {
      id: get("id").value.trim(),
      label: get("label").value.trim(),
      description: get("description").value.trim(),
      system_prompt: get("system_prompt").value.trim(),
    };
    if (!payload.id || !payload.label || !payload.system_prompt) {
      toast("ID, label, and system prompt are required", "error");
      return;
    }
    if (!/^[a-z][a-z0-9_]*$/.test(payload.id)) {
      toast("ID must be snake_case starting with a letter", "error");
      return;
    }
    const r = await fetch("/api/roles", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!r.ok) {
      const j = await r.json().catch(() => ({ detail: "Failed" }));
      toast(`Save failed: ${j.detail}`, "error");
      return;
    }
    toast("Role saved", "success");
    editor.hidden = true;
    await loadMeta();
  };
}

// ---------------------------------------------------------------------------
// Prefs
// ---------------------------------------------------------------------------
function renderPrefs() {
  const themeSel = $("#theme-select");
  themeSel.value = META.prefs.theme || "dark";
  themeSel.onchange = async () => {
    document.documentElement.setAttribute("data-theme", themeSel.value);
    await fetch("/api/prefs", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ updates: { theme: themeSel.value } }),
    });
  };

  const dr = $("#debate-rounds");
  dr.value = META.prefs.debate_rounds || 2;
  dr.onchange = async () => {
    let v = parseInt(dr.value, 10);
    if (isNaN(v) || v < 2) v = 2;
    if (v > 5) v = 5;
    dr.value = v;
    await fetch("/api/prefs", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ updates: { debate_rounds: v } }),
    });
  };

  // Honesty directive
  const hd = $("#honesty-directive");
  const hdStatus = $("#honesty-status");
  if (hd) {
    const updateStatus = (active) => {
      if (active === "") hdStatus.textContent = "Disabled — no directive will be injected.";
      else if (active === META.honesty_directive_default) hdStatus.textContent = "Using shipped default.";
      else hdStatus.textContent = "Custom directive — saved.";
    };
    hd.value = META.honesty_directive_active ?? META.honesty_directive_default;
    updateStatus(hd.value);
    $("#honesty-save").onclick = async () => {
      const val = hd.value;
      const r = await fetch("/api/prefs", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ updates: { honesty_directive: val } }),
      });
      if (!r.ok) { toast("Save failed", "error"); return; }
      META.honesty_directive_active = val;
      META.prefs.honesty_directive = val;
      updateStatus(val);
      toast("Honesty directive saved", "success");
    };
    $("#honesty-reset").onclick = () => {
      hd.value = META.honesty_directive_default;
      updateStatus("(unsaved)");
    };
    $("#honesty-disable").onclick = () => {
      if (!confirm("Disable the honesty directive? Brains may revert to sycophantic / hedging defaults.")) return;
      hd.value = "";
      updateStatus("(unsaved — click Save)");
    };
  }
}

function renderLicense() {
  const status = META.license || { tier: "free", valid: true };
  const statusEl = $("#license-status");
  const activateRow = $("#license-activate-row");
  const feedback = $("#license-feedback");
  if (!statusEl) return;

  feedback.hidden = true;

  if (status.dev_bypass) {
    statusEl.innerHTML = `
      <div style="display:flex;align-items:center;gap:10px;">
        <span class="badge live" style="background:rgba(74,222,128,0.18);color:var(--green);padding:2px 8px;border-radius:4px;font-size:10px;font-weight:600;text-transform:uppercase;letter-spacing:0.05em;">Pro · DEV bypass</span>
        <span style="color:var(--text-dim);font-size:12.5px;">License check bypassed via AICOUNCIL_LICENSE_BYPASS env var.</span>
      </div>`;
    activateRow.hidden = true;
    return;
  }

  // Hide the Buy button if user is already Pro
  const buyLink = $("#license-buy-link");
  if (buyLink) {
    buyLink.hidden = (status.tier === "pro" || status.dev_bypass);
    if (status.buy_url) buyLink.href = status.buy_url;
  }

  if (status.tier === "pro") {
    const ageStr = status.validated_age_days != null
      ? `validated ${status.validated_age_days}d ago`
      : "validated";
    const staleNote = status.stale
      ? `<div style="color:var(--yellow);font-size:12px;margin-top:6px;">⚠ License cache is stale (>7d). Re-activate to refresh.</div>`
      : "";
    statusEl.innerHTML = `
      <div style="display:flex;align-items:center;gap:10px;">
        <span style="background:rgba(74,222,128,0.18);color:var(--green);padding:2px 10px;border-radius:5px;font-size:11px;font-weight:700;letter-spacing:0.05em;">PRO</span>
        <span style="font-size:13.5px;font-weight:500;">${escapeHtml(status.customer_email || "Activated")}</span>
        <span style="font-family:var(--mono);font-size:11px;color:var(--text-faint);">${escapeHtml(status.key_preview || "")}</span>
        <span style="margin-left:auto;font-size:11.5px;color:var(--text-faint);">${escapeHtml(ageStr)}</span>
      </div>${staleNote}
      <div style="margin-top:10px;display:flex;gap:8px;">
        <button id="license-deactivate" class="danger">Deactivate locally</button>
        <button id="license-revalidate">Re-validate</button>
      </div>`;
    activateRow.hidden = true;
    $("#license-deactivate").onclick = async () => {
      if (!confirm("Remove the local license? You can re-activate with the same key later.")) return;
      const r = await fetch("/api/license", { method: "DELETE" });
      if (!r.ok) { toast("Deactivation failed", "error"); return; }
      toast("License removed");
      await loadMeta();
    };
    $("#license-revalidate").onclick = () => {
      // re-show the activate row pre-filled
      activateRow.hidden = false;
      const inp = $("#license-key-input");
      if (inp) inp.focus();
    };
  } else {
    statusEl.innerHTML = `
      <div style="display:flex;align-items:center;gap:10px;">
        <span style="background:var(--surface-2);color:var(--text-dim);padding:2px 10px;border-radius:5px;font-size:11px;font-weight:700;letter-spacing:0.05em;">FREE</span>
        <span style="font-size:13.5px;color:var(--text);">All modes and brains. Built-in roles + templates only.</span>
      </div>
      ${status.store_configured ? "" :
        '<div style="color:var(--yellow);font-size:11.5px;margin-top:6px;">⚠ Developer note: AICOUNCIL_STORE_ID env var not set — any Lemon Squeezy key from any store will validate.</div>'}`;
    activateRow.hidden = false;
  }

  $("#license-activate-btn").onclick = async () => {
    const key = $("#license-key-input").value.trim();
    if (!key) { toast("Paste a license key first", "error"); return; }
    const btn = $("#license-activate-btn");
    btn.disabled = true; btn.textContent = "Validating…";
    try {
      const r = await fetch("/api/license/activate", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ license_key: key }),
      });
      const data = await r.json();
      if (data.ok) {
        feedback.hidden = false;
        feedback.style.background = "rgba(74,222,128,0.10)";
        feedback.style.color = "var(--green)";
        feedback.textContent = "✓ " + data.message;
        toast("Pro activated", "success");
        $("#license-key-input").value = "";
        await loadMeta();
      } else {
        feedback.hidden = false;
        feedback.style.background = "rgba(255,107,129,0.10)";
        feedback.style.color = "var(--red)";
        feedback.textContent = "✗ " + (data.message || "Validation failed");
      }
    } catch (e) {
      feedback.hidden = false;
      feedback.style.background = "rgba(255,107,129,0.10)";
      feedback.style.color = "var(--red)";
      feedback.textContent = "✗ " + e.message;
    } finally {
      btn.disabled = false; btn.textContent = "Activate";
    }
  };
}

document.addEventListener("DOMContentLoaded", async () => {
  await loadMeta();
  setupTabs();
  setupRoleEditor();
});
