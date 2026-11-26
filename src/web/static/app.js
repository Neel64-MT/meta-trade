const $ = (id) => document.getElementById(id);

let state = { masters: [], running: false, logs: [] };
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
}

function render(opts = {}) {
  setPill(state.running);
  renderMasters();
  renderTape();
  if (opts.keepDetail) {
    if (selectedMasterId && !master()) {
      selectedMasterId = null;
      renderDetail();
    }
    return;
  }
  renderDetail();
}

function linkStatus(masterId, slaveId) {
  const logs = state.logs || [];
  for (const ev of logs) {
    if (ev.master_id !== masterId) continue;
    if (slaveId && ev.slave_id !== slaveId) continue;
    if (!slaveId && ev.slave_id) continue;
    const msg = String(ev.message || "").toLowerCase();
    if (ev.level === "ok" && msg.includes("connected")) return "on";
    if (ev.level === "error") return "err";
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

function renderDetail() {
  const m = master();
  const addBtn = $("btn-add-slave");
  if (!m) {
    $("detail-title").textContent = "Select a master";
    addBtn.hidden = true;
    $("detail").className = "stack muted-box";
    $("detail").textContent = "Choose a master to attach slave accounts and map symbols.";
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
    const demo = document.createElement("div");
    demo.className = "demo-bar";
    demo.innerHTML = `<p>Add a slave and copying starts on its own. Open a trade here to see it on the tape.</p>
      <div class="row-actions">
        <button class="btn small primary" type="button" data-demo="buy">Buy EURUSD 0.10 on master</button>
        <button class="btn small" type="button" data-demo="sell">Sell EURUSD 0.10</button>
        <button class="btn small" type="button" data-demo="gold">Buy XAUUSD 0.10</button>
        <button class="btn small danger" type="button" data-demo="close">Close master trades</button>
      </div>`;
    demo.onclick = async (e) => {
      const act = e.target.dataset.demo;
      if (!act) return;
      try {
        if (act === "close") {
          await api("/api/demo/close-all", { method: "POST", body: JSON.stringify({ login: m.login }) });
          toastOk("Master demo trades closed");
        } else {
          const r = await api("/api/demo/open", {
            method: "POST",
            body: JSON.stringify({
              login: m.login,
              symbol: act === "gold" ? "XAUUSD" : "EURUSD",
              side: act === "sell" ? "sell" : "buy",
              volume: 0.1,
            }),
          });
          toastOk(`Master opened ${r.symbol} ticket ${r.ticket}`);
        }
      } catch (err) {
        toastErr(err.message);
      }
    };
    box.appendChild(demo);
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
    card.innerHTML = `<h3>${escapeHtml(s.name || s.server)}
        ${s.dry_run ? '<span class="flag">dry run</span>' : ""}</h3>
      <div class="meta">${statusDot(linkStatus(m.id, s.id))}${s.login} · ${escapeHtml(s.server)} · ×${s.lot_multiplier} lots</div>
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

function tapeItem(ev) {
  const li = document.createElement("li");
  li.className = ev.level || "info";
  const ms = ev.latency_ms != null ? `<span class="ms">${ev.latency_ms} ms</span>` : "";
  li.innerHTML = `${ms}${escapeHtml(ev.message || "")}`;
  return li;
}

function tapeVisible(ev) {
  if (!selectedMasterId) return true;
  return ev && ev.master_id === selectedMasterId;
}

function setTapeTitle() {
  const title = $("tape-title");
  if (!title) return;
  const m = master();
  title.textContent = m ? `${m.name || m.server} activity` : "All activity";
}

function renderTape() {
  setTapeTitle();
  const tape = $("tape");
  tape.innerHTML = "";
  for (const ev of state.logs || []) {
    if (tapeVisible(ev)) tape.appendChild(tapeItem(ev));
  }
}

function pushTape(ev) {
  if (!ev || !ev.message) return;
  state.logs = [ev, ...(state.logs || [])].slice(0, 100);
  renderMasters();
  if (!tapeVisible(ev)) return;
  const tape = $("tape");
  if (!tape) return;
  tape.prepend(tapeItem(ev));
  while (tape.children.length > 100) tape.removeChild(tape.lastChild);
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
    lot_multiplier: Number($("form-slave").lot_multiplier.value),
    max_lot: Number($("form-slave").max_lot.value),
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

$("btn-start").onclick = async () => {
  try {
    const snap = await api("/api/copier/start", { method: "POST" });
    setPill(snap.running);
    toastOk("Copier started — trades copy in the backend");
  } catch (err) {
    toastErr(err.message);
  }
};

$("btn-stop").onclick = async () => {
  try {
    const snap = await api("/api/copier/stop", { method: "POST" });
    setPill(snap.running);
    toastOk("Copier stopped");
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

refresh();
connectEvents();
