"""Perfiles de descarga: presets editables por el usuario."""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from pathlib import Path

from app.utils.io import read_text_with_backup, write_text_atomic
from app.utils.paths import data_dir


@dataclass
class DownloadProfile:
    name: str
    output_dir: str = ""
    filename_template: str = "%(artist,uploader)s - %(title)s.%(ext)s"
    format_selector: str = "bestaudio/best"
    extract_audio: bool = True
    audio_format: str = "mp3"
    audio_quality: str = "0"
    embed_thumbnail: bool = True
    embed_metadata: bool = True
    embed_subs: bool = False
    subs_langs: str = "es,en"
    retries: int = 5
    fragments: int = 4
    rate_limit: str = ""
    proxy: str = ""
    geo_bypass_country: str = ""
    cookies_from_browser: str = ""
    sponsorblock: bool = False
    sponsorblock_categories: list[str] = field(
        default_factory=lambda: ["sponsor", "selfpromo", "intro", "outro"]
    )
    include_playlist: bool = False
    extra_args: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "DownloadProfile":
        valid = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


DEFAULT_PROFILES = [
    DownloadProfile(name="MP3 320k (max. compatibilidad)",
                    audio_format="mp3", audio_quality="0"),
    DownloadProfile(name="M4A 256k (Apple/Android)",
                    audio_format="m4a", audio_quality="0"),
    DownloadProfile(name="Opus 160k (mejor calidad/size)",
                    audio_format="opus", audio_quality="0"),
    DownloadProfile(name="FLAC (sin perdida)",
                    audio_format="flac"),
    DownloadProfile(name="Video original (sin convertir)",
                    extract_audio=False,
                    format_selector="bestvideo+bestaudio/best"),
]


class ProfileStore:
    def __init__(self):
        self.path = data_dir() / "profiles.json"
        self.profiles: dict[str, DownloadProfile] = {}
        self._load()

    def _load(self):
        data = None
        try:
            raw = read_text_with_backup(self.path)
            data = json.loads(raw)
        except FileNotFoundError:
            data = None
        except Exception:
            data = None

        if isinstance(data, dict):
            loaded: dict[str, DownloadProfile] = {}
            for key, value in data.items():
                if not isinstance(value, dict):
                    continue
                try:
                    profile = DownloadProfile.from_dict(value)
                except (TypeError, ValueError):
                    continue
                # El nombre dentro del JSON manda; la clave es solo el indice.
                if not profile.name:
                    profile.name = str(key)
                loaded[profile.name] = profile
            self.profiles = loaded

        if not self.profiles:
            self._seed_defaults()

    def _seed_defaults(self):
        for p in DEFAULT_PROFILES:
            self.profiles[p.name] = p
        self.save()

    def save(self):
        try:
            data = {k: v.to_dict() for k, v in self.profiles.items()}
            write_text_atomic(
                self.path, json.dumps(data, indent=2, ensure_ascii=False)
            )
        except OSError:
            pass

    def list_names(self) -> list[str]:
        return list(self.profiles.keys())

    def get(self, name: str) -> DownloadProfile | None:
        return self.profiles.get(name)

    def add(self, profile: DownloadProfile):
        self.profiles[profile.name] = profile
        self.save()

    def save_profile(self, profile: DownloadProfile, old_name: str | None = None):
        """Guarda un perfil y, si cambió de nombre, elimina el anterior."""
        if old_name and old_name != profile.name:
            self.profiles.pop(old_name, None)
        self.profiles[profile.name] = profile
        self.save()

    def rename(self, old_name: str, new_name: str):
        if old_name in self.profiles:
            p = self.profiles.pop(old_name)
            p.name = new_name
            self.profiles[new_name] = p
            self.save()

    def remove(self, name: str):
        self.profiles.pop(name, None)
        self.save()
