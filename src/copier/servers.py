from __future__ import annotations

import os
import re
import time
from pathlib import Path

# Common MT5 trade-server names. Typing "lotus" should surface LotusFX live/demo.
KNOWN_SERVERS: list[dict[str, str]] = [
    {"name": "LotusFX-Live", "company": "LotusFX"},
    {"name": "LotusFX-Live2", "company": "LotusFX"},
    {"name": "LotusFX-Demo", "company": "LotusFX"},
    {"name": "LotusFXLtd-Live", "company": "LotusFX"},
    {"name": "VantageInternational-Live", "company": "Vantage"},
    {"name": "VantageInternational-Live 1", "company": "Vantage"},
    {"name": "VantageInternational-Demo", "company": "Vantage"},
    {"name": "VantageInternational-Demo 1", "company": "Vantage"},
    {"name": "VantageInternational-Server", "company": "Vantage"},
    {"name": "ICMarketsSC-MT5", "company": "IC Markets"},
    {"name": "ICMarketsSC-Demo", "company": "IC Markets"},
    {"name": "ICMarketsEU-MT5", "company": "IC Markets"},
    {"name": "Exness-MT5Real", "company": "Exness"},
    {"name": "Exness-MT5Trial", "company": "Exness"},
    {"name": "XMGlobal-MT5", "company": "XM"},
    {"name": "XMGlobal-MT5 2", "company": "XM"},
    {"name": "Pepperstone-MT5-Live01", "company": "Pepperstone"},
    {"name": "Pepperstone-Demo", "company": "Pepperstone"},
    {"name": "FPMarkets-Live", "company": "FP Markets"},
    {"name": "FPMarkets-Demo", "company": "FP Markets"},
    {"name": "Tickmill-Live", "company": "Tickmill"},
    {"name": "Tickmill-Demo", "company": "Tickmill"},
    {"name": "AdmiralMarkets-Live", "company": "Admiral Markets"},
    {"name": "AdmiralMarkets-Demo", "company": "Admiral Markets"},
    {"name": "RoboForex-ECN", "company": "RoboForex"},
    {"name": "RoboForex-Demo", "company": "RoboForex"},
    {"name": "FBS-Real", "company": "FBS"},
    {"name": "FBS-Demo", "company": "FBS"},
    {"name": "MetaQuotes-Demo", "company": "MetaQuotes"},
    {"name": "TradeMate-Demo", "company": "TradeMate presentation"},
    {"name": "LordPrime-Global", "company": "LordPrime"},
]

_SERVER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._+-]*-(Live|Demo|Real|Trial|Server|MT5|ECN|Live\d+|Demo\d+)[A-Za-z0-9 ._+-]*$", re.I)


def _utf16_strings(blob: bytes) -> list[str]:
    chars: list[str] = []
    found: list[str] = []
    i = 0
    while i + 1 < len(blob):
        code = blob[i] | (blob[i + 1] << 8)
        if 32 <= code < 127:
            chars.append(chr(code))
        else:
            if len(chars) >= 6:
                found.append("".join(chars))
            chars = []
        i += 2
    if len(chars) >= 6:
        found.append("".join(chars))
    return found


def servers_from_dat(path: Path) -> list[dict[str, str]]:
    try:
        blob = path.read_bytes()
    except OSError:
        return []
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for text in _utf16_strings(blob):
        name = text.strip()
        if name in seen or len(name) > 80:
            continue
        if not _SERVER_RE.match(name) and "-" not in name:
            continue
        if any(token in name.lower() for token in ("http", "www.", ".com", ".dll", "windows", "program")):
            continue
        if "-" not in name:
            continue
        seen.add(name)
        company = name.split("-", 1)[0]
        out.append({"name": name, "company": company})
    return out


def _dat_candidates() -> list[Path]:
    found: list[Path] = []
    for programs in (
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")),
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")),
    ):
        if not programs.exists():
            continue
        try:
            for child in programs.iterdir():
                for rel in (child / "Config" / "servers.dat", child / "config" / "servers.dat"):
                    if rel.exists():
                        found.append(rel)
        except OSError:
            continue
    appdata = Path(os.environ.get("APPDATA", "")) / "MetaQuotes" / "Terminal"
    if appdata.exists():
        try:
            for terminal in appdata.iterdir():
                dat = terminal / "config" / "servers.dat"
                if dat.exists():
                    found.append(dat)
        except OSError:
            pass
    return found[:40]


_local_cache: tuple[float, list[dict[str, str]]] | None = None


def local_terminal_servers() -> list[dict[str, str]]:
    global _local_cache
    now = time.time()
    if _local_cache and now - _local_cache[0] < 120:
        return _local_cache[1]
    rows: list[dict[str, str]] = []
    for path in _dat_candidates():
        rows.extend(servers_from_dat(path))
    _local_cache = (now, rows)
    return rows


def search_servers(query: str, extra: list[str] | None = None) -> list[dict[str, str]]:
    q = (query or "").strip().lower()
    pool: list[dict[str, str]] = list(KNOWN_SERVERS)
    for name in extra or []:
        name = (name or "").strip()
        if name:
            pool.append({"name": name, "company": name.split("-", 1)[0]})
    try:
        pool.extend(local_terminal_servers())
    except Exception:
        pass
    if len(q) >= 2:
        try:
            from concurrent.futures import ThreadPoolExecutor
            from mt5direct import list_servers as mq_list

            with ThreadPoolExecutor(max_workers=1) as pool_ex:
                names = pool_ex.submit(mq_list, query.strip()).result(timeout=3) or []
            for name in names:
                pool.append({"name": str(name), "company": str(name).split("-", 1)[0]})
        except Exception:
            pass

    unique: dict[str, dict[str, str]] = {}
    for row in pool:
        unique[row["name"]] = row
    rows = list(unique.values())
    if len(q) < 2:
        return sorted(rows, key=lambda r: r["name"].lower())[:30]
    matched = [r for r in rows if q in r["name"].lower() or q in r["company"].lower()]
    matched.sort(key=lambda r: (0 if r["name"].lower().startswith(q) else 1, r["name"].lower()))
    return matched[:40]
