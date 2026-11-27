from __future__ import annotations

import os
from pathlib import Path

ENC_PREFIX = "enc:"


def _key_path() -> Path:
    env = (os.environ.get("TRADEMATE_KEY_FILE") or "").strip()
    if env:
        return Path(env)
    local = os.environ.get("LOCALAPPDATA") or os.environ.get("HOME") or str(Path.home())
    return Path(local) / "TradeMate" / "master.key"


def _load_fernet():
    from cryptography.fernet import Fernet

    raw = (os.environ.get("TRADEMATE_KEY") or "").strip()
    if raw:
        return Fernet(raw.encode("utf-8"))

    path = _key_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        key = path.read_bytes().strip()
    else:
        key = Fernet.generate_key()
        path.write_bytes(key)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    return Fernet(key)


def encrypt_secret(plain: str) -> str:
    text = plain or ""
    if not text or text.startswith(ENC_PREFIX):
        return text
    token = _load_fernet().encrypt(text.encode("utf-8")).decode("ascii")
    return ENC_PREFIX + token


def decrypt_secret(value: str) -> str:
    text = value or ""
    if not text.startswith(ENC_PREFIX):
        return text
    token = text[len(ENC_PREFIX) :].encode("ascii")
    return _load_fernet().decrypt(token).decode("utf-8")


def is_encrypted(value: str) -> bool:
    return (value or "").startswith(ENC_PREFIX)
