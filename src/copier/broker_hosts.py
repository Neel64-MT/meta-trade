from __future__ import annotations

import json
import threading
from pathlib import Path

from copier.store import DATA_DIR

HOSTS_PATH = DATA_DIR / "broker_hosts.json"
_lock = threading.Lock()


def _read(path: Path | None = None) -> dict[str, str]:
    target = path or HOSTS_PATH
    if not target.exists():
        return {}
    try:
        raw = json.loads(target.read_text(encoding="utf-8") or "{}")
    except json.JSONDecodeError:
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, str] = {}
    for key, value in raw.items():
        server = str(key or "").strip()
        host = str(value or "").strip()
        if server and host:
            out[server.lower()] = host
    return out


def _write(data: dict[str, str], path: Path | None = None) -> None:
    target = path or HOSTS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")


def remembered_host(server: str, path: Path | None = None) -> str | None:
    key = (server or "").strip().lower()
    if not key:
        return None
    with _lock:
        return _read(path).get(key)


def remember_host(server: str, host: str, path: Path | None = None) -> None:
    key = (server or "").strip().lower()
    value = (host or "").strip()
    if not key or not value:
        return
    with _lock:
        data = _read(path)
        if data.get(key) == value:
            return
        data[key] = value
        _write(data, path)
