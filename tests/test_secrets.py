from pathlib import Path

from cryptography.fernet import Fernet

from copier.models import AppConfig, MasterAccount, SlaveAccount
from copier.secrets import ENC_PREFIX, decrypt_secret, encrypt_secret, is_encrypted
from copier.store import ConfigStore


def test_encrypt_decrypt_roundtrip(monkeypatch, tmp_path: Path):
    key = Fernet.generate_key().decode("ascii")
    monkeypatch.setenv("TRADEMATE_KEY", key)
    cipher = encrypt_secret("RhA@demo")
    assert cipher.startswith(ENC_PREFIX)
    assert is_encrypted(cipher)
    assert decrypt_secret(cipher) == "RhA@demo"
    assert encrypt_secret(cipher) == cipher


def test_config_migrates_plaintext_on_load(monkeypatch, tmp_path: Path):
    key = Fernet.generate_key().decode("ascii")
    monkeypatch.setenv("TRADEMATE_KEY", key)
    path = tmp_path / "config.json"
    raw = AppConfig(
        masters=[
            MasterAccount(
                id="m1",
                server="MetaQuotes-Demo",
                login=111,
                password="plain-master",
                slaves=[
                    SlaveAccount(
                        id="s1",
                        server="TradeMate-Demo",
                        login=10001,
                        password="plain-slave",
                    )
                ],
            )
        ]
    )
    path.write_text(raw.model_dump_json(indent=2), encoding="utf-8")
    store = ConfigStore(path)
    loaded = store.get()
    assert loaded.masters[0].password == "plain-master"
    assert loaded.masters[0].slaves[0].password == "plain-slave"
    on_disk = path.read_text(encoding="utf-8")
    assert "plain-master" not in on_disk
    assert "plain-slave" not in on_disk
    assert ENC_PREFIX in on_disk
