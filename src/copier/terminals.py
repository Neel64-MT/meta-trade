from __future__ import annotations

import os
import re
from pathlib import Path


def find_terminals() -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    roots = [
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")),
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")),
        Path.home() / "AppData" / "Local" / "Programs",
        Path.home() / "Desktop",
    ]
    for root in roots:
        if not root.exists():
            continue
        try:
            children = list(root.iterdir())
        except OSError:
            continue
        for child in children:
            exe = child / "terminal64.exe"
            if not exe.exists():
                continue
            path = str(child.resolve())
            key = path.lower()
            if key in seen:
                continue
            seen.add(key)
            found.append({"name": child.name, "path": path})
    return sorted(found, key=lambda r: r["name"].lower())


def _tokens(server: str) -> list[str]:
    return [t for t in re.split(r"[^a-z0-9]+", server.lower()) if len(t) >= 3]


def resolve_mt5_path(server: str, current: str = "", used: list[str] | None = None) -> str:
    """Pick an installed MT5 folder so the website does not ask for a path."""
    if (current or "").strip():
        return current.strip()
    terminals = find_terminals()
    if not terminals:
        return current or ""
    used_l = {u.lower() for u in (used or []) if u}
    tokens = _tokens(server)
    ranked: list[tuple[int, dict[str, str]]] = []
    for item in terminals:
        hay = f"{item['name']} {item['path']}".lower()
        score = sum(4 if tok in hay else 0 for tok in tokens)
        if item["path"].lower() in used_l:
            score -= 10
        ranked.append((score, item))
    ranked.sort(key=lambda x: (-x[0], x[1]["name"].lower()))
    best_score, best = ranked[0]
    if best_score > 0:
        return best["path"]
    unused = [t for t in terminals if t["path"].lower() not in used_l]
    if unused:
        return unused[0]["path"]
    return terminals[0]["path"]
