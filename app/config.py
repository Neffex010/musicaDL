"""Configuracion global de la app (persistente en data/config.json)."""
from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from pathlib import Path

from app.utils.io import read_text_with_backup, write_text_atomic
from app.utils.paths import data_dir


@dataclass
class AppConfig:
    theme: str = "dark"
    language: str = "es"
    channel: str = "stable"
    check_updates_on_start: bool = True
    default_profile: str = "MP3 320k (max. compatibilidad)"
    max_workers: int = 2
    default_output_dir: str = ""
    open_folder_on_finish: bool = True
    notify_on_finish: bool = True
    # Reintento automatico de descargas fallidas por causas temporales.
    auto_retry: bool = True
    retry_attempts: int = 3
    retry_delay: int = 15
    # Limite global de descarga en KB/s (0 = sin limite).
    speed_limit_kbps: int = 0
    use_proxy: bool = False
    proxy_url: str = ""
    auto_update_engines: bool = True
    last_engine_check: str = ""
    # Vacio = usar el manifiesto por defecto del actualizador.
    manifest_url: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "AppConfig":
        if not isinstance(d, dict):
            return cls()
        valid = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


class ConfigStore:
    def __init__(self):
        self.path: Path = data_dir() / "config.json"
        self.cfg: AppConfig = self._load()

    def _load(self) -> AppConfig:
        try:
            raw = read_text_with_backup(self.path)
        except FileNotFoundError:
            return AppConfig()
        try:
            data = json.loads(raw)
        except Exception:
            return AppConfig()
        return AppConfig.from_dict(data)

    def save(self):
        try:
            write_text_atomic(
                self.path,
                json.dumps(self.cfg.to_dict(), indent=2, ensure_ascii=False),
            )
        except OSError:
            # La app nunca debe caerse por no poder guardar los ajustes.
            pass

    def get(self) -> AppConfig:
        return self.cfg

    def update(self, **kwargs):
        for k, v in kwargs.items():
            if hasattr(self.cfg, k):
                setattr(self.cfg, k, v)
        self.save()
