from __future__ import annotations

import os
import re
import shutil
import time
from pathlib import Path

from copier.store import ROOT
from copier.terminals import find_terminals

TERMINALS_DIR = ROOT / "data" / "terminals"
BASE_DIR = TERMINALS_DIR / "_base"
LOCK = TERMINALS_DIR / "_base.lock"


def account_folder(login: int, server: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{int(login)}_{server.strip()}")[:80]
    return TERMINALS_DIR / (safe or str(int(login)))


def _exe_in(folder: Path) -> Path | None:
    for name in ("terminal64.exe", "terminal.exe"):
        path = folder / name
        if path.exists():
            return path
    return None


def find_source_install() -> Path | None:
    for item in find_terminals():
        folder = Path(item["path"])
        if _exe_in(folder):
            return folder
    fallback = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "MetaTrader 5"
    if _exe_in(fallback):
        return fallback
    return None


def _clone(src: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    skip_dirs = {"logs", "tester", "bases", ".git"}
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d.lower() not in skip_dirs]
        rel = Path(root).relative_to(src)
        target_dir = dest / rel
        target_dir.mkdir(parents=True, exist_ok=True)
        for name in files:
            if name.lower().endswith(".log"):
                continue
            source_file = Path(root) / name
            dest_file = target_dir / name
            if dest_file.exists():
                continue
            try:
                os.link(source_file, dest_file)
            except OSError:
                shutil.copy2(source_file, dest_file)


def _locked(fn):
    TERMINALS_DIR.mkdir(parents=True, exist_ok=True)
    deadline = time.time() + 240
    while True:
        try:
            handle = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(handle)
            break
        except FileExistsError:
            if time.time() > deadline:
                try:
                    LOCK.unlink()
                except OSError:
                    pass
                continue
            time.sleep(0.3)
    try:
        return fn()
    finally:
        try:
            LOCK.unlink()
        except OSError:
            pass


def ensure_portable_terminal(login: int, server: str) -> str:
    """One desktop MT5 can log into one account. Clone it so each login has its own copy."""
    dest = account_folder(login, server)
    existing = _exe_in(dest)
    if existing:
        (dest / "portable.ini").write_text("", encoding="utf-8")
        return str(existing)

    def inner() -> str:
        ready = _exe_in(dest)
        if ready:
            (dest / "portable.ini").write_text("", encoding="utf-8")
            return str(ready)
        if _exe_in(BASE_DIR) is None:
            source = find_source_install()
            if source is None:
                raise FileNotFoundError("No MetaTrader 5 install found on this computer")
            _clone(source, BASE_DIR)
            (BASE_DIR / "portable.ini").write_text("", encoding="utf-8")
        _clone(BASE_DIR, dest)
        (dest / "portable.ini").write_text("", encoding="utf-8")
        exe = _exe_in(dest)
        if exe is None:
            raise FileNotFoundError("Could not create a private MetaTrader 5 copy")
        return str(exe)

    return _locked(inner)
