from __future__ import annotations

from copier.mt5_client import ProbeResult
from copier.session_factory import probe_broker


def probe_isolated(path: str, login: int, password: str, server: str, timeout: float = 180.0) -> ProbeResult:
    try:
        return probe_broker(int(login), password, server, path or "")
    except Exception as exc:
        return ProbeResult(ok=False, error=f"Could not connect: {exc}")
