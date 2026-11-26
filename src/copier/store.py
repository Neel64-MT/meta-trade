from __future__ import annotations

import json
import threading
from pathlib import Path

from copier.models import AppConfig, MasterAccount, SlaveAccount, SymbolMap

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
CONFIG_PATH = DATA_DIR / "config.json"


class ConfigStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or CONFIG_PATH
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._write(AppConfig())

    def _read(self) -> AppConfig:
        raw = json.loads(self.path.read_text(encoding="utf-8") or "{}")
        return AppConfig.model_validate(raw)

    def _write(self, cfg: AppConfig) -> None:
        self.path.write_text(cfg.model_dump_json(indent=2), encoding="utf-8")

    def get(self) -> AppConfig:
        with self._lock:
            return self._read()

    def save(self, cfg: AppConfig) -> AppConfig:
        with self._lock:
            self._write(cfg)
            return cfg

    def add_master(self, master: MasterAccount) -> MasterAccount:
        with self._lock:
            cfg = self._read()
            cfg.masters.append(master)
            self._write(cfg)
            return master

    def update_master(self, master_id: str, **fields) -> MasterAccount:
        with self._lock:
            cfg = self._read()
            master = self._master(cfg, master_id)
            data = master.model_dump()
            data.update({k: v for k, v in fields.items() if v is not None and k != "slaves"})
            updated = MasterAccount.model_validate({**data, "slaves": master.slaves})
            cfg.masters = [updated if m.id == master_id else m for m in cfg.masters]
            self._write(cfg)
            return updated

    def delete_master(self, master_id: str) -> None:
        with self._lock:
            cfg = self._read()
            cfg.masters = [m for m in cfg.masters if m.id != master_id]
            self._write(cfg)

    def add_slave(self, master_id: str, slave: SlaveAccount) -> SlaveAccount:
        with self._lock:
            cfg = self._read()
            master = self._master(cfg, master_id)
            master.slaves.append(slave)
            self._write(cfg)
            return slave

    def update_slave(self, master_id: str, slave_id: str, **fields) -> SlaveAccount:
        with self._lock:
            cfg = self._read()
            master = self._master(cfg, master_id)
            slave = self._slave(master, slave_id)
            data = slave.model_dump()
            maps = fields.pop("symbol_maps", None)
            data.update({k: v for k, v in fields.items() if v is not None})
            if maps is not None:
                data["symbol_maps"] = maps
            updated = SlaveAccount.model_validate(data)
            master.slaves = [updated if s.id == slave_id else s for s in master.slaves]
            self._write(cfg)
            return updated

    def set_maps(self, master_id: str, slave_id: str, maps: list[SymbolMap]) -> SlaveAccount:
        return self.update_slave(master_id, slave_id, symbol_maps=[m.model_dump() for m in maps])

    def delete_slave(self, master_id: str, slave_id: str) -> None:
        with self._lock:
            cfg = self._read()
            master = self._master(cfg, master_id)
            master.slaves = [s for s in master.slaves if s.id != slave_id]
            self._write(cfg)

    def find_master(self, master_id: str) -> MasterAccount:
        return self._master(self.get(), master_id)

    @staticmethod
    def _master(cfg: AppConfig, master_id: str) -> MasterAccount:
        for m in cfg.masters:
            if m.id == master_id:
                return m
        raise KeyError(f"Master {master_id} not found")

    @staticmethod
    def _slave(master: MasterAccount, slave_id: str) -> SlaveAccount:
        for s in master.slaves:
            if s.id == slave_id:
                return s
        raise KeyError(f"Slave {slave_id} not found")
