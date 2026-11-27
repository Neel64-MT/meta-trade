# TradeMate (meta-trader) — Full Context for ChatGPT

Paste this file into ChatGPT when you need help with this project. It describes the product, architecture, APIs, UI, demos, known limits, and how it compares to Duplikium.

**Security:** This file may include demo passwords. Do not commit live broker passwords to public repos. Prefer rotating MetaQuotes demo passwords after sharing.

---

## 1. What this product is

**TradeMate** (repo folder `meta-trader`, also called Relay in older docs) is a **local web trade-copier** for MetaTrader 5–style accounts.

- You open a website on your PC: `http://127.0.0.1:8000`
- You add **N masters**, each with **M slaves**
- Each slave has **lot rules** and a **symbol map** (e.g. master `XAUUSD` → slave `GOLD`)
- When the **master** opens/closes/partials/modifies SL-TP, TradeMate **automatically** copies to every slave under that master
- There is **no Buy/Sell button** in the cockpit for normal use. Trades come from the master’s broker session (MT5 desktop, MetaQuotes web terminal, or the in-app `TradeMate-Demo` ledger via API)

**Inspiration:** Duplikium Remote Trade Copier — same form fields (server, login, password), but Duplikium runs in **their cloud**. TradeMate runs on **this computer**.

---

## 2. How to run

```bat
cd C:\Users\MTPC-359\Desktop\Project\meta-trader
.venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

- Python **3.12** venv is used (`.venv`). MetaTrader5 package does not install cleanly on very new Python versions.
- Open **http://127.0.0.1:8000**
- Config: `data/config.json` (gitignored)
- Tests: `set PYTHONPATH=src` then `pytest -q`

### Requirements (`requirements.txt`)

- fastapi, uvicorn, pydantic
- **mt5direct** — broker web-terminal protocol (no desktop app)
- **MetaTrader5** — official desktop Python API
- pytest, httpx

---

## 3. Product UX (current)

### Cockpit layout

1. **Left — Masters**  
   - Add master / Load presentation  
   - Click a master → filter live tape to that master + show open positions  
   - Click same master again → show **all** activity  

2. **Center — Selected master**  
   - Edit / Test / Remove master  
   - Add / edit / remove slaves  
   - Per slave: lot multiplier, max lot, reverse, risk %, dry run, symbol maps  
   - Status dots: idle / connecting / connected / error (from backend `links`, not guessed from logs)

3. **Right — Live tape**  
   - Fed by **Server-Sent Events** (`GET /api/events`), **not** a 1.5s page refresh  
   - Shows connects, opens, closes, errors, latency ms  

### Header status

- Pill: **Copying** / **Idle**
- **Pause** / **Resume** only (no big “Start copier” button)
- Copying **auto-starts** when you add a slave, save maps, Load presentation, or call `/api/copier/ensure`

### Login rules

- Login is the **account number (digits only)**
- Not email, not MQL5 community name (e.g. `xavier_20262027` fails)

---

## 4. Architecture

```
Browser (index.html + app.js)
    │  REST: masters/slaves/maps/probe/demo/copier
    │  SSE:  /api/events  → log | link | status | positions
    ▼
FastAPI (src/web/app.py)
    ▼
CopierManager (src/copier/manager.py)
    │  incremental workers (start/stop only diffs)
    │  shared Manager.Queue fan-out per slave
    ▼
master_loop  ──copy events──►  slave_loop(s)
    │                              │
    ▼                              ▼
open_broker_session()         open_broker_session()
    │                              │
    ├─ TradeMate-Demo (in-app)     │
    ├─ mt5direct web protocol      │
    └─ desktop MT5 portable clone  │
```

### Connection order (`session_factory.open_broker_session`)

1. If server is `TradeMate-Demo` / `demo` → in-app **DemoMt5Session**
2. Else try **DirectMt5Session** (mt5direct web terminal)
   - Known host for MetaQuotes-Demo: `web.metatrader.app`
   - Remember successful hosts in `data/broker_hosts.json`
3. Else **RealMt5Session** via private portable copy under `data/terminals/<login>_<server>/` (cloned once from installed MT5)

### Copy engine

- `MasterTracker` (`engine.py`) diffs positions → events: `open`, `close`, `partial`, `modify`
- `SlaveExecutor` (`executor.py`) applies events with:
  - symbol map (unmapped = skip)
  - `lot_multiplier` / `max_lot`
  - optional `risk_percent` (equity-based sizing when > 0)
  - optional `reverse` (flip buy/sell)
  - `dry_run` (log only)
- Ticket binding in `tickets.py` — no duplicate reopen; manual slave close is abandoned
- Close only after master history confirms (avoids mass-close on brief disconnect)

### Incremental workers (Duplikium Layer 1)

- One process per master, one per slave
- Adding a slave does **not** restart every other account
- Slave queues must be **`Manager.Queue()`** on Windows (plain `multiprocessing.Queue` inside `Manager.dict` crashes with “Queue objects should only be shared…”)

---

## 5. Important source files

| Path | Role |
|---|---|
| `run.py` | Starts uvicorn on `127.0.0.1:8000` |
| `src/web/app.py` | FastAPI routes |
| `src/web/static/index.html` | Cockpit shell |
| `src/web/static/app.js` | UI, SSE, maps, pause/resume |
| `src/web/static/styles.css` | Theme + map-row input alignment |
| `src/copier/manager.py` | Workers, SSE broadcast, ensure_running |
| `src/copier/workers.py` | master_loop / slave_loop |
| `src/copier/session_factory.py` | Hybrid connect |
| `src/copier/direct_client.py` | mt5direct session |
| `src/copier/mt5_client.py` | Desktop MetaTrader5 session |
| `src/copier/demo_broker.py` | In-app demo broker + presentation seed |
| `src/copier/executor.py` | Slave order execution |
| `src/copier/engine.py` | Master position diff |
| `src/copier/lots.py` | Lot math |
| `src/copier/portables.py` | Per-login MT5 clones |
| `src/copier/broker_hosts.py` | Persist web hosts |
| `src/copier/store.py` | `data/config.json` |
| `data/config.json` | Live account config (gitignored) |
| `data/demo_ledger.json` | Demo broker positions (gitignored) |
| `data/broker_hosts.json` | Cached web hosts (gitignored) |
| `data/terminals/` | Portable MT5 copies (gitignored) |

---

## 6. HTTP API (summary)

| Method | Path | Purpose |
|---|---|---|
| GET | `/` | UI |
| GET | `/api/state` | masters (passwords masked), running, workers, logs, links, positions |
| GET | `/api/events` | SSE stream: `{type: log\|link\|status\|positions}` |
| GET | `/api/logs` | Recent logs |
| GET | `/api/servers?q=` | Server autocomplete |
| POST | `/api/probe` | Test connection |
| POST/PUT/DELETE | `/api/masters...` | CRUD masters |
| POST/PUT/DELETE | `/api/masters/{id}/slaves...` | CRUD slaves |
| PUT | `/api/masters/{id}/slaves/{id}/maps` | Symbol maps |
| POST | `/api/copier/ensure` | Start/stop diffs (auto-start) |
| POST | `/api/copier/start` | Full start |
| POST | `/api/copier/stop` | Pause all |
| POST | `/api/demo/seed` | Load 3 masters + 7 TradeMate-Demo slaves |
| POST | `/api/demo/open` | Inject trade on TradeMate-Demo login |
| POST | `/api/demo/close-all` | Close TradeMate-Demo positions |

### Inject a demo master trade (no UI Buy button)

```bash
curl -X POST http://127.0.0.1:8000/api/demo/open ^
  -H "Content-Type: application/json" ^
  -d "{\"login\":10001,\"symbol\":\"EURUSD\",\"side\":\"buy\",\"volume\":0.1}"
```

---

## 7. Presentation / demo brokers

### A) In-app `TradeMate-Demo` (always works offline of real brokers)

Server name: **`TradeMate-Demo`**

| Role | Login | Password | Notes |
|---|---|---|---|
| Gold Master | 10001 | MasterDemo1 | |
| Gold Full | 10002 | SlaveDemo1 | ×1.0 |
| Gold Half | 10003 | SlaveDemo2 | ×0.5, XAUUSD→GOLD |
| Gold Double | 10004 | SlaveDemo3 | ×2.0 |
| FX Master | 10011 | MasterDemo2 | |
| FX Same | 10012 | SlaveDemo4 | ×1.0 EURUSD |
| FX Quarter | 10013 | SlaveDemo5 | ×0.25 |
| Mixed Master | 10021 | MasterDemo3 | |
| Mixed EUR | 10022 | SlaveDemo6 | EURUSD only |
| Mixed Gold | 10023 | SlaveDemo7 | XAUUSD→GOLD ×1.5 |

UI: **Load presentation** seeds all of the above and starts copying.

### B) Real MetaQuotes-Demo (web protocol works)

Use a **fresh MetaQuotes-Demo** login from [MetaTrader 5](https://www.metatrader5.com/) or the web terminal. Do **not** paste live passwords into this file.

| Field | Value |
|---|---|
| Server | `MetaQuotes-Demo` |
| Login / password | From your local `data/config.json` (encrypted at rest) or a new demo account |
| Web host | `web.metatrader.app` |

**Proven path (credentials stay local):** Master via mt5direct → trade on MetaQuotes → TradeMate-Demo slaves copy with mapped lots.

LotusFX / LordPrime often have **no discoverable web terminal**; they need desktop MT5 portable clones.

---

## 8. How copying works (user-facing)

1. Connect master (server + login + password). Test connection.
2. Add slaves under that master; set lots + symbol maps; save.
3. Backend auto-starts workers (`ensure_running`).
4. Place a trade **on the master** (MT5 app, MetaQuotes web terminal, or `/api/demo/open` for TradeMate-Demo).
5. Live tape shows slave opens with sized lots. No Buy/Sell in TradeMate UI.

Copied: open, full close, partial close (proportional), SL/TP modify.  
Pending orders: only after they fill into a position.

---

## 9. Comparison to Duplikium

| Topic | Duplikium | TradeMate |
|---|---|---|
| Where copy runs | Their cloud 24/7 | This PC while `run.py` is up |
| Form fields | server, login, password | Same |
| Broker catalog | Thousands, staff-added | Web discovery + remembered hosts + local MT5 |
| Platforms | MT4/MT5/cTrader/… | MT5-shaped (+ in-app demo) |
| Risk / reverse | Rich cockpit | `risk_percent`, `reverse`, multiplier, max lot |
| Auto-start | Connect accounts | Add slave → ensure_running |
| Activity filter | Per account | Click master / click again for all |

### Done (Layer 1 “Duplikium-like cockpit”)

- Incremental workers  
- Structured link status + SSE  
- Live positions for selected master  
- Reverse + risk %  
- Broker host memory  
- Auto-start; Pause/Resume instead of Start  
- Demo UI matches live (no Buy/Sell bar)

### Not done yet (later layers)

- VPS / Windows service for 24/7  
- User login / HTTPS multi-user cockpit  
- Deal-stream (vs position polling) for lower latency  
- Huge broker directory  
- MT4 / cTrader adapters  

---

## 10. Known bugs / pitfalls already fixed

1. **Page refresh wiped symbol map rows** — removed polling redraw; tape is SSE-only.  
2. **Windows Queue crash** — use `Manager.Queue()` for slave fan-out, not plain `mp.Queue` in `Manager.dict`.  
3. **Login must be digits** — community usernames fail.  
4. **Symbol map inputs vertically misaligned** — fixed CSS height/padding/line-height on `.map-row input`.  
5. **Port 8000 conflicts** — only one uvicorn; kill old PID if bind fails.

---

## 11. Git / branch notes

- GitHub: `https://github.com/Neel64-MT/meta-trade` (branch historically `development`)
- Do **not** commit/push unless the user asks
- Do **not** commit `data/config.json` passwords

---

## 12. What ChatGPT should assume when helping

- Prefer **Python 3.12** + existing FastAPI/vanilla JS stack (no React rewrite unless asked)
- Keep Duplikium-like UX: auto-start, SSE tape, no fake Buy/Sell for live parity
- Real broker demos need **working** server/login/password; never invent MetaQuotes passwords
- For presentations without a real broker, use **TradeMate-Demo** + `/api/demo/open` or Load presentation
- When changing workers, remember Windows spawn + Manager.Queue rules
- Keep changes focused; don’t expand scope into VPS/MT4 unless requested

---

## 13. Quick verification checklist

1. `python run.py` → open `http://127.0.0.1:8000`  
2. Load presentation **or** add a MetaQuotes-Demo master (from local config) + TradeMate-Demo slaves  
3. Wait for green connected dots  
4. Trade on master (web terminal or `/api/demo/open`)  
5. Tape shows slave opens with correct lot multipliers  
6. Click master → filtered tape + positions; click again → all activity  

---

*Generated for sharing with ChatGPT as project context. Update this file when major architecture or demo credentials change.*
