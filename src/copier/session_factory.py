from __future__ import annotations

from copier.demo_broker import DemoMt5Session, is_demo_server
from copier.direct_client import DirectMt5Session
from copier.mt5_client import ProbeResult, RealMt5Session
from copier.portables import ensure_portable_terminal
from copier.terminals import find_terminals, resolve_mt5_path


def open_broker_session(login: int, password: str, server: str, web_url: str = ""):
    """Presentation demo, then online broker, then a private local MT5 copy."""
    if is_demo_server(server):
        demo = DemoMt5Session()
        err = demo.connect(web_url or "", login, password, server)
        if err:
            return None, err
        return demo, None

    web = DirectMt5Session()
    web_err = web.connect(web_url or "", login, password, server)
    if web_err is None:
        return web, None

    local = RealMt5Session()
    candidates: list[str] = []
    hint = (web_url or "").strip()
    if hint and not hint.startswith("http"):
        candidates.append(hint)
    try:
        candidates.append(ensure_portable_terminal(login, server))
    except Exception:
        fallback = resolve_mt5_path(server, "")
        if fallback:
            candidates.append(fallback)
        candidates.append("")
        candidates.extend(t["path"] for t in find_terminals())

    seen: set[str] = set()
    last_local = None
    for candidate in candidates:
        key = candidate.lower()
        if key in seen:
            continue
        seen.add(key)
        err = local.connect(candidate, login, password, server)
        if err is None:
            return local, None
        last_local = err
        local.shutdown()
        local = RealMt5Session()

    extra = (
        f" {last_local}"
        if last_local and "not found" not in last_local.lower() and "no metatrader" not in last_local.lower()
        else ""
    )
    return None, (
        f"{web_err} "
        "If this broker has no web trader, install MetaTrader 5 once on this computer. "
        "This app makes a private copy for each account so you can add as many masters and slaves as you want."
        f"{extra}"
    )


def probe_broker(login: int, password: str, server: str, web_url: str = "") -> ProbeResult:
    session, err = open_broker_session(login, password, server, web_url)
    if err or session is None:
        return ProbeResult(ok=False, error=err or "Could not connect.")
    try:
        return ProbeResult(
            ok=True,
            symbols=session.symbols(),
            account=session.account_label(),
            login=login,
            server=server,
        )
    finally:
        session.shutdown()
