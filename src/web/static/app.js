const $ = (id) => document.getElementById(id);

let state = { masters: [], running: false, logs: [], links: {}, positions: {} };
let selectedMasterId = null;
let editingMasterId = null;
let editingSlaveId = null;
let masterSymbols = [];
let slaveSymbols = [];

function toast(message, kind = "ok") {
  const openDlg = document.querySelector("dialog[open]");
  const stack = (openDlg && openDlg.querySelector(".toast-stack")) || $("toasts");
  if (!stack) return;
  const el = document.createElement("div");
  el.className = "toast " + (kind === "ok" ? "ok" : "error");
  el.textContent = message;
  stack.appendChild(el);
  setTimeout(() => {
    el.remove();
  }, 5000);
}

function toastOk(message) {
  toast(message, "ok");
}

function toastErr(message) {
  toast(message, "error");
}

function friendlyError(detail) {
  if (!detail) return "Something went wrong. Please try again.";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const first = detail[0];
    if (!first) return "Please check the form";
    if (typeof first === "string") return first;
    const loc = (first.loc || []).join(".");
    if (String(loc).includes("login")) return "Enter the account login number";
    if (String(loc).includes("server")) return "Enter the server name";
    if (first.msg) return String(first.msg).replace(/^Value error, /, "");
  }
  return "Please check the form and try again.";
}

function parseLogin(value) {
  const digits = String(value || "").replace(/\s/g, "");
  if (!digits) return null;
  if (!/^\d+$/.test(digits)) return null;
  return Number(digits);
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(friendlyError(data.detail || res.statusText));
  }
  return data;
}

async function refresh(opts = {}) {
  state = await api("/api/state");
  render({ keepDetail: !!opts.keepDetail });
}

function setPill(running) {
  state.running = !!running;
  $("run-pill").textContent = state.running ? "Copying" : "Idle";
  $("run-pill").className = "pill " + (state.running ? "on" : "off");
  const pause = $("btn-pause");
  if (!pause) return;
  const hasPairs = (state.masters || []).some((m) => (m.slaves || []).length);
  if (state.running) {
    pause.hidden = false;
    pause.textContent = "Pause";
    pause.className = "btn ghost";
  } else if (hasPairs) {
    pause.hidden = false;
    pause.textContent = "Resume";
    pause.className = "btn primary";
  } else {
    pause.hidden = true;
  }
}

function render(opts = {}) {
  setPill(state.running);
  renderMasters();
  renderTape();
  renderQuickStart();
  renderPositions();
  if (opts.keepDetail) {
    if (selectedMasterId && !master()) {
      selectedMasterId = null;
      renderDetail();
      renderPositions();
    }
    return;
  }
  renderDetail();
}

function linkKey(masterId, slaveId) {
  return slaveId ? `${masterId}:${slaveId}` : masterId;
}

function linkStatus(masterId, slaveId) {
  const links = state.links || {};
  const link = links[linkKey(masterId, slaveId || "")];
  if (link) {
    if (link.state === "connected") return "on";
    if (link.state === "connecting") return "busy";
    if (link.state === "error") return "err";
    return "";
  }
  if (state.running) return "busy";
  return "";
}

function statusDot(kind) {
  if (!kind) return "";
  return `<span class="status-dot ${kind}"></span>`;
}

function renderMasters() {
  const root = $("masters");
  root.innerHTML = "";
  if (!state.masters.length) {
    root.innerHTML = '<div class="muted-box">No masters yet. Click Add master — there is no limit.</div>';
    return;
  }
  for (const m of state.masters) {
    const el = document.createElement("article");
    el.className = "card" + (m.id === selectedMasterId ? " active" : "");
    const st = linkStatus(m.id, "");
    el.innerHTML = `<h3>${statusDot(st)}${escapeHtml(m.name || m.server)}</h3>
      <div class="meta">${m.login} · ${escapeHtml(m.server)} · ${m.slaves.length} slave(s)</div>`;
    el.onclick = () => {
      selectedMasterId = selectedMasterId === m.id ? null : m.id;
      render();
    };
    root.appendChild(el);
  }
}

function master() {
  return state.masters.find((m) => m.id === selectedMasterId);
}

function pad2(n) {
  return String(n).padStart(2, "0");
}

/** @returns {{ date: string, time: string }} DD/MM/YYYY and h:mm:ss AM/PM */
function formatStamp(input) {
  let d = null;
  if (input == null || input === "" || input === 0) {
    return { date: "—", time: "—" };
  }
  if (input instanceof Date) {
    d = input;
  } else if (typeof input === "number") {
    // MT5 time_msc is ms; unix seconds if small
    const ms = input > 1e12 ? input : input > 1e10 ? input : input * 1000;
    d = new Date(ms);
  } else if (typeof input === "string" && input.trim()) {
    const n = Number(input);
    if (!Number.isNaN(n) && n > 0) return formatStamp(n);
    d = new Date(input);
  }
  if (!d || Number.isNaN(d.getTime())) return { date: "—", time: "—" };
  const date = `${pad2(d.getDate())}/${pad2(d.getMonth() + 1)}/${d.getFullYear()}`;
  let h = d.getHours();
  const ampm = h >= 12 ? "PM" : "AM";
  h = h % 12;
  if (h === 0) h = 12;
  const time = `${h}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())} ${ampm}`;
  return { date, time };
}

function stampFromEvent(ev) {
  if (ev && ev.ts) return formatStamp(ev.ts);
  return formatStamp(Date.now() / 1000);
}

function renderPositions() {
  const panel = $("positions-panel");
  const body = $("positions-body");
  const empty = $("positions-empty");
  if (!panel || !body || !empty) return;
  const m = master();
  if (!m) {
    panel.hidden = true;
    body.innerHTML = "";
    const up = $("unmatched-panel");
    if (up) up.hidden = true;
    return;
  }
  panel.hidden = false;
  const rows = (state.positions && state.positions[m.id]) || [];
  body.innerHTML = "";
  if (!rows.length) {
    empty.hidden = false;
  } else {
    empty.hidden = true;
    for (const p of rows) {
      const tr = document.createElement("tr");
      const side = Number(p.type) === 1 ? "sell" : "buy";
      const stamp = formatStamp(p.time_msc || 0);
      tr.innerHTML = `<td>${escapeHtml(p.symbol || "")}</td>
      <td>${side}</td>
      <td>${escapeHtml(String(p.volume ?? ""))}</td>
      <td>${escapeHtml(String(p.ticket ?? ""))}</td>
      <td>${escapeHtml(stamp.date)}</td>
      <td>${escapeHtml(stamp.time)}</td>`;
      body.appendChild(tr);
    }
  }
  refreshUnmatched();
}

let _unmatchedAt = 0;
let _unmatchedBusy = false;
async function refreshUnmatched(force = false) {
  const panel = $("unmatched-panel");
  const body = $("unmatched-body");
  const empty = $("unmatched-empty");
  const table = $("unmatched-table");
  if (!panel || !body || !empty || !table) return;
  const m = master();
  if (!m) {
    panel.hidden = true;
    body.innerHTML = "";
    return;
  }
  // Avoid hammering SQLite — was locking the slave worker off the copy path.
  const now = Date.now();
  if (!force && (_unmatchedBusy || now - _unmatchedAt < 5000)) return;
  _unmatchedBusy = true;
  _unmatchedAt = now;
  panel.hidden = false;
  try {
    const data = await api(`/api/masters/${m.id}/reconciliation`);
    const rows = data.unmatched || [];
    body.innerHTML = "";
    if (!rows.length) {
      empty.hidden = false;
      empty.textContent = "Positions match.";
      table.hidden = true;
      return;
    }
    empty.hidden = true;
    table.hidden = false;
    for (const r of rows) {
      const tr = document.createElement("tr");
      const status = r.status === "missing_on_slave" ? "missing" : "extra";
      const label = r.status === "missing_on_slave" ? "missing" : "extra";
      const stamp = formatStamp(r.time_msc || r.updated_at || 0);
      tr.innerHTML = `<td class="status-${status}">${label}</td>
        <td>${escapeHtml(r.symbol || "—")}</td>
        <td>${escapeHtml(String(r.master_ticket ?? ""))}</td>
        <td>${escapeHtml(r.slave_name || r.slave_id || "")}${r.slave_ticket != null ? " #" + escapeHtml(String(r.slave_ticket)) : ""}</td>
        <td>${escapeHtml(stamp.date)}</td>
        <td>${escapeHtml(stamp.time)}</td>`;
      body.appendChild(tr);
    }
  } catch (err) {
    empty.hidden = false;
    empty.textContent = err.message || "Could not load unmatched";
    table.hidden = true;
  } finally {
    _unmatchedBusy = false;
  }
}

function renderDetail() {
  const m = master();
  const addBtn = $("btn-add-slave");
  if (!m) {
    $("detail-title").textContent = "Select a master";
    addBtn.hidden = true;
    $("detail").className = "stack muted-box";
    $("detail").textContent = "Choose a master to attach slave accounts and map symbols.";
    renderPositions();
    refreshUnmatched();
    return;
  }
  addBtn.hidden = false;
  $("detail-title").textContent = m.name || m.server;
  const box = $("detail");
  box.className = "stack";
  box.innerHTML = "";

  const head = document.createElement("div");
  head.className = "row-actions";
  head.innerHTML = `<button class="btn small" type="button" data-act="edit-master">Edit master</button>
    <button class="btn small" type="button" data-act="probe-master">Test master</button>
    <button class="btn small danger" type="button" data-act="del-master">Remove</button>`;
  box.appendChild(head);

  if (String(m.server || "").toLowerCase() === "trademate-demo") {
    const note = document.createElement("p");
    note.className = "demo-note";
    note.textContent =
      "Same as live: activity appears when the master opens a trade. Inject a test fill (no MT5): curl -X POST http://127.0.0.1:8000/api/demo/open -H \"Content-Type: application/json\" -d \"{\\\"login\\\":10001,\\\"symbol\\\":\\\"EURUSD\\\",\\\"side\\\":\\\"buy\\\",\\\"volume\\\":0.1}\"";
    box.appendChild(note);
  }

  if (!m.slaves.length) {
    const empty = document.createElement("div");
    empty.className = "muted-box";
    empty.textContent = "Click Add slave — there is no limit. Then map symbols. Only mapped symbols are copied.";
    box.appendChild(empty);
  }

  for (const s of m.slaves) {
    const card = document.createElement("article");
    card.className = "slave";
    const maps = s.symbol_maps || [];
    const risk = Number(s.risk_percent || 0) > 0 ? ` · risk ${s.risk_percent}%` : "";
    const rev = s.reverse ? '<span class="flag">reverse</span>' : "";
    card.innerHTML = `<h3>${escapeHtml(s.name || s.server)}
        ${s.dry_run ? '<span class="flag">dry run</span>' : ""}${rev}</h3>
      <div class="meta">${statusDot(linkStatus(m.id, s.id))}${s.login} · ${escapeHtml(s.server)} · ×${s.lot_multiplier} lots${risk}</div>
      <div class="row-actions">
        <button class="btn small" data-act="edit-slave" data-id="${s.id}">Edit</button>
        <button class="btn small" data-act="probe-slave" data-id="${s.id}">Load symbols</button>
        <button class="btn small danger" data-act="del-slave" data-id="${s.id}">Remove</button>
      </div>
      <p class="meta">Symbol map (master → slave). Type both names, then Save maps.</p>
      <div class="maps" data-id="${s.id}"></div>
      <div class="row-actions">
        <button class="btn small" data-act="add-map" data-id="${s.id}">Add symbol</button>
        <button class="btn small primary" data-act="save-maps" data-id="${s.id}">Save maps</button>
      </div>`;
    box.appendChild(card);
    const mapsEl = card.querySelector(".maps");
    if (!maps.length) addMapRow(mapsEl, "", "");
    else maps.forEach((row) => addMapRow(mapsEl, row.master_symbol, row.slave_symbol));
  }

  head.onclick = async (e) => {
    const act = e.target.dataset.act;
    if (act === "edit-master") openMaster(m);
    if (act === "del-master") {
      if (confirm("Remove this master and its slaves?")) {
        try {
          await api(`/api/masters/${m.id}`, { method: "DELETE" });
          selectedMasterId = null;
          await refresh();
          toastOk("Master removed");
        } catch (err) {
          toastErr(err.message);
        }
      }
    }
    if (act === "probe-master") {
      try {
        const r = await api("/api/probe", {
          method: "POST",
          body: JSON.stringify({
            server: m.server,
            login: m.login,
            master_id: m.id,
          }),
        });
        if (!r.ok) toastErr(r.error);
        else {
          masterSymbols = r.symbols || [];
          fillDatalists();
          toastOk(`Connected ${r.account} · ${masterSymbols.length} symbols`);
        }
      } catch (err) {
        toastErr(err.message);
      }
    }
  };

  box.onclick = async (e) => {
    const btn = e.target.closest("button");
    if (!btn) return;
    const act = btn.dataset.act;
    if (act === "drop-row") {
      btn.closest(".map-row")?.remove();
      return;
    }
    const id = btn.dataset.id;
    const slave = m.slaves.find((x) => x.id === id);
    if (act === "edit-slave") openSlave(slave);
    if (act === "del-slave") {
      if (confirm("Remove this slave?")) {
        try {
          await api(`/api/masters/${m.id}/slaves/${id}`, { method: "DELETE" });
          await refresh();
          await ensureCopy();
          toastOk("Slave removed");
        } catch (err) {
          toastErr(err.message);
        }
      }
    }
    if (act === "add-map") {
      const mapsEl = btn.closest(".slave").querySelector(".maps");
      addMapRow(mapsEl, "", "");
      const last = mapsEl.querySelector(".map-row:last-child input");
      if (last) last.focus();
    }
    if (act === "save-maps") {
      const rows = [...btn.closest(".slave").querySelectorAll(".map-row")].map((row) => ({
        master_symbol: row.querySelector('[data-k="m"]').value.trim(),
        slave_symbol: row.querySelector('[data-k="s"]').value.trim(),
      })).filter((r) => r.master_symbol && r.slave_symbol);
      try {
        await api(`/api/masters/${m.id}/slaves/${id}/maps`, {
          method: "PUT",
          body: JSON.stringify({ symbol_maps: rows }),
        });
        await refresh();
        await ensureCopy();
        toastOk("Symbol map saved — copying restarted");
      } catch (err) {
        toastErr(err.message);
      }
    }
    if (act === "probe-slave") {
      try {
        const r = await api("/api/probe", {
          method: "POST",
          body: JSON.stringify({
            server: slave.server,
            login: slave.login,
            master_id: m.id,
            slave_id: slave.id,
          }),
        });
        if (!r.ok) toastErr(r.error);
        else {
          slaveSymbols = r.symbols || [];
          fillDatalists();
          toastOk(`Connected ${r.account} · ${slaveSymbols.length} symbols`);
        }
      } catch (err) {
        toastErr(err.message);
      }
    }
  };
}

function fillDatalists() {
  const ensure = (id, names) => {
    let el = document.getElementById(id);
    if (!el) {
      el = document.createElement("datalist");
      el.id = id;
      document.body.appendChild(el);
    }
    el.innerHTML = (names || []).map((n) => `<option value="${escapeAttr(n)}"></option>`).join("");
  };
  ensure("m-sym", masterSymbols);
  ensure("s-sym", slaveSymbols);
}

function addMapRow(parent, masterSym, slaveSym) {
  if (!parent) return;
  fillDatalists();
  const row = document.createElement("div");
  row.className = "map-row";
  row.innerHTML = `<input data-k="m" list="m-sym" placeholder="Master symbol e.g. EURUSD" value="${escapeAttr(masterSym)}" />
    <span class="arrow">→</span>
    <input data-k="s" list="s-sym" placeholder="Slave symbol e.g. EURUSD" value="${escapeAttr(slaveSym)}" />
    <button type="button" class="btn small danger" data-act="drop-row">×</button>`;
  parent.appendChild(row);
}

function accountLabel(masterId, slaveId) {
  const m = (state.masters || []).find((x) => x.id === masterId);
  const masterName = m ? m.name || m.server || masterId : masterId || "";
  if (!slaveId) return masterName;
  const s = m && (m.slaves || []).find((x) => x.id === slaveId);
  const slaveName = s ? s.name || s.server || slaveId : slaveId;
  return masterName ? `${masterName} → ${slaveName}` : slaveName;
}

function tapeItem(ev) {
  const li = document.createElement("li");
  li.className = ev.level || "info";
  const stamp = stampFromEvent(ev);
  const ms = ev.latency_ms != null ? `<span class="ms">${ev.latency_ms} ms</span>` : "";
  const who = accountLabel(ev.master_id || "", ev.slave_id || "");
  const whoHtml = who ? `<div class="who">${escapeHtml(who)}</div>` : "";
  li.innerHTML = `${ms}${whoHtml}<div class="when">${escapeHtml(stamp.date)} · ${escapeHtml(stamp.time)}</div><div class="msg">${escapeHtml(ev.message || "")}</div>`;
  return li;
}

function tapeVisible(ev) {
  if (!selectedMasterId) return true;
  return ev && ev.master_id === selectedMasterId;
}

function isMasterTapeEvent(ev) {
  return !ev.slave_id;
}

function isSlaveTapeEvent(ev) {
  return !!ev.slave_id;
}

function setTapeTitle() {
  const title = $("tape-title");
  if (!title) return;
  const m = master();
  title.textContent = m ? `${m.name || m.server} · live orders` : "Live orders";
}

function fillTapeList(listId, emptyId, filterFn) {
  const list = $(listId);
  const empty = $(emptyId);
  if (!list) return;
  list.innerHTML = "";
  let count = 0;
  for (const ev of state.logs || []) {
    if (!tapeVisible(ev) || !filterFn(ev)) continue;
    list.appendChild(tapeItem(ev));
    count += 1;
  }
  if (empty) empty.hidden = count > 0;
}

function renderConnectedSummary() {
  const el = $("connected-summary");
  if (!el) return;
  const links = state.links || {};
  let masters = 0;
  let slaves = 0;
  for (const link of Object.values(links)) {
    if (link.state !== "connected") continue;
    if (link.slave_id) slaves += 1;
    else masters += 1;
  }
  const workers = state.workers != null ? state.workers : masters + slaves;
  el.textContent = state.running
    ? `${masters} master · ${slaves} slave connected · ${workers} workers`
    : masters + slaves
      ? `${masters} master · ${slaves} slave last seen · paused`
      : "No accounts connected yet";
}

function renderTape() {
  setTapeTitle();
  renderConnectedSummary();
  fillTapeList("tape-master", "tape-master-empty", isMasterTapeEvent);
  fillTapeList("tape-slave", "tape-slave-empty", isSlaveTapeEvent);
}

function pushTape(ev) {
  if (!ev || !ev.message) return;
  state.logs = [ev, ...(state.logs || [])].slice(0, 100);
  renderMasters();
  renderQuickStart();
  if (!tapeVisible(ev)) return;
  const listId = isSlaveTapeEvent(ev) ? "tape-slave" : "tape-master";
  const emptyId = isSlaveTapeEvent(ev) ? "tape-slave-empty" : "tape-master-empty";
  const list = $(listId);
  const empty = $(emptyId);
  if (!list) return;
  list.prepend(tapeItem(ev));
  if (empty) empty.hidden = true;
  while (list.children.length > 80) list.removeChild(list.lastChild);
}

function renderQuickStart() {
  const steps = {
    master: (state.masters || []).length > 0,
    slave: (state.masters || []).some((m) => (m.slaves || []).length > 0),
    connected: false,
    trade: false,
  };
  const links = state.links || {};
  let masterOk = false;
  let slaveOk = false;
  for (const m of state.masters || []) {
    const ml = links[linkKey(m.id, "")];
    if (ml && ml.state === "connected") masterOk = true;
    for (const s of m.slaves || []) {
      const sl = links[linkKey(m.id, s.id)];
      if (sl && sl.state === "connected") slaveOk = true;
    }
  }
  steps.connected = !!(state.running && masterOk && slaveOk);
  steps.trade = (state.logs || []).some(
    (ev) => tapeVisible(ev) && isSlaveTapeEvent(ev) && /opened/i.test(ev.message || "")
  );

  const order = ["master", "slave", "connected", "trade"];
  let activeSet = false;
  for (const key of order) {
    const li = document.querySelector(`#quick-steps li[data-step="${key}"]`);
    if (!li) continue;
    li.classList.toggle("done", !!steps[key]);
    const isActive = !steps[key] && !activeSet;
    li.classList.toggle("active", isActive);
    if (isActive) activeSet = true;
  }

  const hint = $("quick-hint");
  if (!hint) return;
  if (!steps.master) hint.textContent = "Start by adding a MetaQuotes-Demo master (same login you use in the web terminal).";
  else if (!steps.slave) hint.textContent = "Add at least one slave under that master (TradeMate-Demo works for a free POC).";
  else if (!steps.connected) hint.textContent = "Waiting for connections… Resume if paused. Master uses the web protocol — desktop MT5 can stay closed.";
  else if (!steps.trade)
    hint.innerHTML =
      'POC ready. In <a href="https://web.metatrader.app" target="_blank" rel="noopener">web.metatrader.app</a> log into the master and open EURUSD — Slave orders should update within about a second.';
  else hint.textContent = "Copy working — master trade appeared on Slave orders.";
}

function applyLink(msg) {
  if (!msg || !msg.master_id) return;
  state.links = state.links || {};
  const key = linkKey(msg.master_id, msg.slave_id || "");
  state.links[key] = {
    state: msg.state || "idle",
    label: msg.label || "",
    master_id: msg.master_id,
    slave_id: msg.slave_id || "",
  };
  renderMasters();
  renderQuickStart();
  renderConnectedSummary();
  if (selectedMasterId) renderDetail();
}

function applyPositions(msg) {
  if (!msg || !msg.master_id) return;
  state.positions = state.positions || {};
  state.positions[msg.master_id] = msg.positions || [];
  if (selectedMasterId === msg.master_id) {
    renderPositions();
  }
}

async function ensureCopy() {
  try {
    const snap = await api("/api/copier/ensure", { method: "POST" });
    setPill(snap.running);
  } catch (err) {
    toastErr(err.message);
  }
}

function connectEvents() {
  const source = new EventSource("/api/events");
  source.onmessage = (e) => {
    let msg;
    try {
      msg = JSON.parse(e.data);
    } catch {
      return;
    }
    if (msg.type === "status") {
      setPill(msg.running);
      renderMasters();
      renderQuickStart();
      renderConnectedSummary();
      return;
    }
    if (msg.type === "link") {
      applyLink(msg);
      return;
    }
    if (msg.type === "links" && msg.links) {
      state.links = msg.links;
      renderMasters();
      renderQuickStart();
      renderConnectedSummary();
      return;
    }
    if (msg.type === "positions") {
      applyPositions(msg);
      return;
    }
    if (msg.type === "log" && msg.event) {
      pushTape(msg.event);
    }
  };
}

function openMaster(m) {
  editingMasterId = m ? m.id : null;
  $("dlg-master-title").textContent = m ? "Edit master" : "Add master";
  const f = $("form-master");
  f.name.value = m?.name || "";
  f.server.value = m?.server || "";
  f.login.value = m?.login || "";
  f.password.value = "";
  if (f.web_url) f.web_url.value = (m?.mt5_path || "").startsWith("http") ? m.mt5_path : "";
  f.copy_existing.checked = !!m?.copy_existing;
  $("master-probe").textContent = "";
  $("dlg-master").showModal();
}

function openSlave(s) {
  editingSlaveId = s ? s.id : null;
  $("dlg-slave-title").textContent = s ? "Edit slave" : "Add slave";
  const f = $("form-slave");
  f.name.value = s?.name || "";
  f.server.value = s?.server || "";
  f.login.value = s?.login || "";
  f.password.value = "";
  if (f.web_url) f.web_url.value = (s?.mt5_path || "").startsWith("http") ? s.mt5_path : "";
  f.lot_multiplier.value = s?.lot_multiplier ?? 1;
  f.max_lot.value = s?.max_lot ?? 10;
  if (f.risk_percent) f.risk_percent.value = s?.risk_percent ?? 0;
  if (f.reverse) f.reverse.checked = s ? !!s.reverse : false;
  f.dry_run.checked = s ? !!s.dry_run : true;
  $("slave-probe").textContent = "";
  $("dlg-slave").showModal();
}

function formPayload(form, extra = {}) {
  const data = Object.fromEntries(new FormData(form).entries());
  const login = parseLogin(data.login);
  if (login == null) {
    throw new Error("Enter the account login number");
  }
  if (!String(data.server || "").trim()) {
    throw new Error("Enter the server name");
  }
  return {
    name: data.name || "",
    server: String(data.server).trim(),
    login,
    password: data.password || "",
    mt5_path: String(data.web_url || "").trim(),
    ...extra,
  };
}

function bindServerSuggest(form) {
  const wrap = form.querySelector(".suggest");
  if (!wrap || wrap.dataset.bound) return;
  wrap.dataset.bound = "1";
  const input = wrap.querySelector('input[name="server"]');
  const list = wrap.querySelector(".suggest-list");
  let timer = null;
  let items = [];
  let active = -1;

  const hide = () => {
    list.hidden = true;
    list.innerHTML = "";
    active = -1;
  };

  const paint = () => {
    [...list.querySelectorAll("button")].forEach((b, i) => b.classList.toggle("active", i === active));
  };

  const pick = (name) => {
    input.value = name;
    hide();
  };

  const show = (rows) => {
    items = rows;
    active = rows.length ? 0 : -1;
    if (!rows.length) {
      hide();
      return;
    }
    list.hidden = false;
    list.innerHTML = rows
      .map(
        (r) =>
          `<button type="button" data-name="${escapeAttr(r.name)}">${escapeHtml(r.name)}<span class="co">${escapeHtml(
            r.company || ""
          )}</span></button>`
      )
      .join("");
    list.querySelectorAll("button").forEach((btn) => {
      btn.onmousedown = (e) => {
        e.preventDefault();
        pick(btn.dataset.name);
      };
    });
    paint();
  };

  input.addEventListener("input", () => {
    clearTimeout(timer);
    const q = input.value.trim();
    if (q.length < 2) {
      hide();
      return;
    }
    timer = setTimeout(async () => {
      try {
        const data = await api("/api/servers?q=" + encodeURIComponent(q));
        if (input.value.trim() !== q) return;
        show(data.servers || []);
      } catch {
        hide();
      }
    }, 180);
  });

  input.addEventListener("keydown", (e) => {
    if (list.hidden) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      active = Math.min(items.length - 1, active + 1);
      paint();
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      active = Math.max(0, active - 1);
      paint();
    } else if (e.key === "Enter" && active >= 0 && items[active]) {
      e.preventDefault();
      pick(items[active].name);
    } else if (e.key === "Escape") {
      hide();
    }
  });

  input.addEventListener("blur", () => setTimeout(hide, 150));
}

bindServerSuggest($("form-master"));
bindServerSuggest($("form-slave"));

$("btn-add-master").onclick = () => openMaster(null);
$("btn-load-demo").onclick = async () => {
  try {
    const created = await api("/api/demo/seed", { method: "POST" });
    selectedMasterId = created.id;
    await refresh();
    await ensureCopy();
    toastOk("3 masters and 7 slaves loaded — copying started");
  } catch (err) {
    toastErr(err.message);
  }
};
$("btn-add-slave").onclick = () => openSlave(null);
$("cancel-master").onclick = () => $("dlg-master").close();
$("cancel-slave").onclick = () => $("dlg-slave").close();

$("form-master").onsubmit = async (e) => {
  e.preventDefault();
  const body = formPayload($("form-master"), { copy_existing: $("form-master").copy_existing.checked });
  try {
    if (editingMasterId) {
      await api(`/api/masters/${editingMasterId}`, { method: "PUT", body: JSON.stringify(body) });
    } else {
      const created = await api("/api/masters", { method: "POST", body: JSON.stringify(body) });
      selectedMasterId = created.id;
    }
    $("dlg-master").close();
    await refresh();
    toastOk(editingMasterId ? "Master updated" : "Master saved");
  } catch (err) {
    toastErr(err.message);
  }
};

$("form-slave").onsubmit = async (e) => {
  e.preventDefault();
  const m = master();
  const body = formPayload($("form-slave"), {
    dry_run: $("form-slave").dry_run.checked,
    reverse: !!$("form-slave").reverse?.checked,
    lot_multiplier: Number($("form-slave").lot_multiplier.value),
    max_lot: Number($("form-slave").max_lot.value),
    risk_percent: Number($("form-slave").risk_percent?.value || 0),
  });
  try {
    if (editingSlaveId) {
      await api(`/api/masters/${m.id}/slaves/${editingSlaveId}`, { method: "PUT", body: JSON.stringify(body) });
    } else {
      await api(`/api/masters/${m.id}/slaves`, { method: "POST", body: JSON.stringify(body) });
    }
    $("dlg-slave").close();
    await refresh();
    await ensureCopy();
    toastOk(editingSlaveId ? "Slave updated — copying restarted" : "Slave added — copying started");
  } catch (err) {
    toastErr(err.message);
  }
};

$("probe-master").onclick = async () => {
  const f = $("form-master");
  const login = parseLogin(f.login.value);
  if (login == null) {
    toastErr("Enter the account login number");
    return;
  }
  $("master-probe").textContent = "Connecting…";
  try {
    const r = await api("/api/probe", {
      method: "POST",
      body: JSON.stringify({
        server: f.server.value,
        login,
        password: f.password.value,
        mt5_path: (f.web_url && f.web_url.value) || "",
        master_id: editingMasterId,
      }),
    });
    if (r.ok) {
      masterSymbols = r.symbols || [];
      $("master-probe").textContent = "";
      toastOk(`Connected ${r.account} · ${masterSymbols.length} symbols`);
    } else {
      $("master-probe").textContent = "";
      toastErr(r.error);
    }
  } catch (err) {
    $("master-probe").textContent = "";
    toastErr(err.message);
  }
};

$("probe-slave").onclick = async () => {
  const f = $("form-slave");
  const login = parseLogin(f.login.value);
  if (login == null) {
    toastErr("Enter the account login number");
    return;
  }
  $("slave-probe").textContent = "Connecting…";
  try {
    const r = await api("/api/probe", {
      method: "POST",
      body: JSON.stringify({
        server: f.server.value,
        login,
        password: f.password.value,
        mt5_path: (f.web_url && f.web_url.value) || "",
        master_id: selectedMasterId,
        slave_id: editingSlaveId,
      }),
    });
    if (r.ok) {
      slaveSymbols = r.symbols || [];
      $("slave-probe").textContent = "";
      toastOk(`Connected ${r.account} · ${slaveSymbols.length} symbols`);
    } else {
      $("slave-probe").textContent = "";
      toastErr(r.error);
    }
  } catch (err) {
    $("slave-probe").textContent = "";
    toastErr(err.message);
  }
};

$("btn-pause").onclick = async () => {
  try {
    if (state.running) {
      const snap = await api("/api/copier/stop", { method: "POST" });
      setPill(snap.running);
      toastOk("Copying paused");
    } else {
      await ensureCopy();
      toastOk("Copying resumed");
    }
  } catch (err) {
    toastErr(err.message);
  }
};

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function escapeAttr(s) {
  return escapeHtml(s || "");
}

(async function boot() {
  await refresh();
  connectEvents();
  const hasPairs = (state.masters || []).some((m) => (m.slaves || []).length);
  if (hasPairs && !state.running) {
    await ensureCopy();
    await refresh({ keepDetail: true });
  }
})();
