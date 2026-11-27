# TradeMate — free local MT5 trade copier

Copy trades from one or more **master** MetaTrader 5 accounts onto any number of **slave** accounts. Each master only copies to its own slaves. Each slave has its own symbol map so broker names can differ (`XAUUSD` → `XAUUSD+`).

**Free POC (no login, no cloud fees):** open [http://127.0.0.1:8000](http://127.0.0.1:8000), connect a MetaQuotes-Demo master + slaves, place a trade on the master in the [MetaQuotes web terminal](https://web.metatrader.app), and watch **Master orders** / **Slave orders** update in real time.

Add any number of masters, and any number of slaves under each master. The website only needs **server, login, password**.

- Brokers with an MT5 web terminal (for example MetaQuotes-Demo) connect over the network. One TradeMate process can hold many accounts.
- Brokers with no web terminal (LotusFX, some others) use the MetaTrader 5 app. Install MT5 **once**. TradeMate makes a private copy per account so many masters and slaves can run at the same time.

Login is the **account number** (digits only), not an email or MQL5 community name.

## What you need

- Internet access.
- Master: server name, login, password (investor/read-only is fine for the master).
- Each slave: server, login, and the **full trading** password.
- Hedging accounts copy 1:1 more cleanly than netting.
- Gold and indices can have different contract sizes across brokers.

## Install

Python 3.10 or newer.

```bat
cd C:\Users\MTPC-359\Desktop\Project\meta-trader
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python run.py
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000).

## POC flow

1. **Add master** — e.g. `MetaQuotes-Demo`, login, password. Test connection.
2. **Add slave** under that master (TradeMate-Demo is fine for a free demo). Turn **Dry run** off when you want real slave orders. Map symbols.
3. Wait until the header shows **Copying** and the Quick Start step “Wait for connected” is green (auto-starts when a slave is saved).
4. In [web.metatrader.app](https://web.metatrader.app), log into the **same master** and open a small EURUSD trade.
5. TradeMate **Master orders** shows the detect; **Slave orders** shows each slave open with latency ms.

Copied events: new positions, full close, partial close (same proportion), SL/TP changes. Pending orders copy only after they fill.

## Safety

- Dry run logs what would happen and does not send slave orders.
- A brief master disconnect does not mass-close slaves. A close is applied only after the master deal history confirms it.
- Restart does not duplicate tickets already copied.
- If you close a slave trade yourself, it is not reopened.

Typical delay is tens to a few hundred milliseconds plus the slave broker’s fill time.

## Config

Accounts are stored in `data/config.json` (gitignored). See `data/config.example.json`. Do not commit live passwords.

## Tests

```bat
set PYTHONPATH=src
pytest -q
```
