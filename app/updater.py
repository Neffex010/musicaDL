"""Auto-actualizacion de la app y de los motores (yt-dlp, ffmpeg)."""
from __future__ import annotations

import json
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import requests

from app.utils.hash import sha256_file
from app.utils.io import write_text_atomic
from app.utils.log import log
from app.utils.paths import data_dir, engines_dir

YTDLP_RELEASES = "https://api.github.com/repos/yt-dlp/yt-dlp/releases/latest"
FFMPEG_RELEASES = "https://api.github.com/repos/GyanD/codexffmpeg/releases/latest"
MANIFEST_URL = "https://raw.githubusercontent.com/Neffex010/musicaDL/main/releases/latest.json"

ProgressCB = Callable[[int, int], None]
ProxyProvider = Callable[[], str]


@dataclass
class UpdateInfo:
    app_version: str | None = None
    app_url: str | None = None
    app_sha256: str | None = None
    changelog: str = ""
    engines: dict = field(default_factory=dict)


def _url_error(url: str) -> str:
    """Exige HTTPS; permite HTTP solo contra localhost (pruebas)."""
    parsed = urlparse(url or "")
    if parsed.scheme == "https":
        return ""
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "http" and host in {"127.0.0.1", "localhost", "::1"}:
        return ""
    return "La URL debe usar HTTPS (http solo se permite en localhost)."


def _download(url: str, dest: Path, progress: ProgressCB | None = None,
              proxies: dict | None = None) -> None:
    with requests.get(url, stream=True, timeout=60, proxies=proxies) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length", 0))
        downloaded = 0
        with open(dest, "wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 16):
                f.write(chunk)
                downloaded += len(chunk)
                if progress:
                    progress(downloaded, total)


class Updater:
    def __init__(self, current_version: str, channel: str = "stable",
                 manifest_url: str = "", proxy_provider: ProxyProvider | None = None):
        self.current = current_version
        self.channel = channel
        self.manifest_url = (manifest_url or "").strip() or MANIFEST_URL
        self.proxy_provider = proxy_provider or (lambda: "")
        # Ultimo error legible de la ultima comprobacion (vacio si fue bien).
        self.last_error = ""

    # ----------------------------------------------------------- utilidades
    def set_manifest_url(self, url: str) -> None:
        self.manifest_url = (url or "").strip() or MANIFEST_URL

    def _proxies(self) -> dict | None:
        try:
            proxy = self.proxy_provider()
        except Exception:
            proxy = ""
        proxy = (proxy or "").strip()
        if not proxy:
            return None
        return {"http": proxy, "https": proxy}

    def local_engine_versions(self) -> dict[str, str]:
        versions: dict[str, str] = {}
        for name in ("yt-dlp", "ffmpeg"):
            path = engines_dir() / f"{name}.version"
            try:
                versions[name] = path.read_text(encoding="utf-8").strip()
            except OSError:
                versions[name] = ""
        return versions

    def _fetch_manifest(self) -> dict | None:
        """Descarga y valida el manifiesto. Deja el motivo en ``last_error``."""
        self.last_error = ""
        error = _url_error(self.manifest_url)
        if error:
            self.last_error = error
            return None
        try:
            r = requests.get(self.manifest_url, timeout=10,
                             proxies=self._proxies())
            if r.status_code != 200:
                self.last_error = f"El manifiesto respondio HTTP {r.status_code}."
                return None
            try:
                manifest = r.json()
            except ValueError:
                self.last_error = "El manifiesto no es un JSON valido."
                return None
            if not isinstance(manifest, dict):
                self.last_error = "El manifiesto tiene un formato inesperado."
                return None
            return manifest
        except Exception as e:
            self.last_error = f"No se pudo consultar el manifiesto: {e}"
            log.warning(f"_fetch_manifest: {e}")
            return None

    @staticmethod
    def _verify_sha(path: Path, expected: str | None, label: str) -> None:
        if not expected:
            return
        actual = sha256_file(path)
        if actual.lower() != str(expected).strip().lower():
            path.unlink(missing_ok=True)
            raise RuntimeError(f"Hash SHA256 no coincide para {label}")

    # --------------------------------------------------------------- app
    def check_app_update(self) -> UpdateInfo | None:
        manifest = self._fetch_manifest()
        if manifest is None:
            return None
        if manifest.get("channel") != self.channel:
            return None
        version = str(manifest.get("version", "") or "")
        if not version or not _newer(version, self.current):
            return None
        dl = (manifest.get("downloads") or {}).get("windows-x64", {})
        return UpdateInfo(
            app_version=version,
            app_url=dl.get("url"),
            app_sha256=dl.get("sha256"),
            changelog=manifest.get("changelog", ""),
            engines=manifest.get("engines", {}),
        )

    def download_app_update(self, info: UpdateInfo,
                            progress: ProgressCB | None = None) -> Path:
        if not info.app_url:
            raise RuntimeError("No hay URL de descarga")
        error = _url_error(info.app_url)
        if error:
            raise RuntimeError(error)
        tmp = Path(tempfile.gettempdir()) / f"musicaDL-{info.app_version}.zip"
        _download(info.app_url, tmp, progress, self._proxies())
        self._verify_sha(tmp, info.app_sha256, "la aplicacion")
        marker = data_dir() / "pending_update.json"
        write_text_atomic(marker, json.dumps({
            "zip": str(tmp),
            "version": info.app_version,
        }))
        return tmp

    # ------------------------------------------------------------- motores
    def get_latest_ytdlp_version(self) -> str | None:
        try:
            r = requests.get(YTDLP_RELEASES, timeout=10,
                             proxies=self._proxies())
            r.raise_for_status()
            return r.json().get("tag_name", "").lstrip("v") or None
        except Exception:
            return None

    def get_latest_ffmpeg_version(self) -> tuple[str | None, str | None]:
        try:
            r = requests.get(FFMPEG_RELEASES, timeout=10,
                             proxies=self._proxies())
            r.raise_for_status()
            data = r.json()
            ver = data.get("tag_name", "").lstrip("v")
            for asset in data.get("assets", []):
                if "essentials_build.zip" in asset["name"]:
                    return ver, asset["browser_download_url"]
            return ver, None
        except Exception:
            return None, None

    def update_ytdlp(self, progress: ProgressCB | None = None,
                     version: str | None = None,
                     url: str | None = None,
                     sha256: str | None = None) -> str:
        ver = version or self.get_latest_ytdlp_version()
        if not ver:
            raise RuntimeError("No se pudo obtener la ultima version de yt-dlp")
        url = url or (
            f"https://github.com/yt-dlp/yt-dlp/releases/download/{ver}/yt-dlp.exe"
        )
        tmp = Path(tempfile.gettempdir()) / "yt-dlp-new.exe"
        _download(url, tmp, progress, self._proxies())
        self._verify_sha(tmp, sha256, "yt-dlp")
        target = engines_dir() / "yt-dlp.exe"
        _safe_replace(tmp, target)
        write_text_atomic(engines_dir() / "yt-dlp.version", ver)
        log.info(f"yt-dlp actualizado a {ver}")
        return ver

    def update_ffmpeg(self, progress: ProgressCB | None = None,
                      url: str | None = None,
                      sha256: str | None = None,
                      version: str | None = None) -> str:
        ver = version
        url = url or None
        if not ver or not url:
            latest_ver, latest_url = self.get_latest_ffmpeg_version()
            ver = ver or latest_ver
            url = url or latest_url
        if not ver or not url:
            raise RuntimeError("No se pudo obtener la ultima version de ffmpeg")
        tmp = Path(tempfile.gettempdir()) / "ffmpeg.zip"
        _download(url, tmp, progress, self._proxies())
        self._verify_sha(tmp, sha256, "ffmpeg")
        target_dir = engines_dir()
        with zipfile.ZipFile(tmp) as zf:
            for member in zf.namelist():
                if member.endswith("bin/ffmpeg.exe"):
                    data = zf.read(member)
                    _safe_replace_bytes(data, target_dir / "ffmpeg.exe")
                elif member.endswith("bin/ffprobe.exe"):
                    data = zf.read(member)
                    _safe_replace_bytes(data, target_dir / "ffprobe.exe")
        tmp.unlink(missing_ok=True)
        write_text_atomic(target_dir / "ffmpeg.version", ver)
        log.info(f"ffmpeg actualizado a {ver}")
        return ver

    @staticmethod
    def _engine_entry(engines: dict, name: str) -> dict:
        entry = engines.get(name) if isinstance(engines, dict) else None
        return entry if isinstance(entry, dict) else {}

    def update_engines_if_needed(
        self, progress: ProgressCB | None = None
    ) -> dict[str, str]:
        """Actualiza solo lo que cambio, usando el manifiesto si lo detalla.

        Si el manifiesto no trae ``version``/``url``/``sha256`` para un motor,
        se consulta GitHub como hasta ahora.
        """
        manifest = self._fetch_manifest()
        engines = manifest.get("engines", {}) if isinstance(manifest, dict) else {}
        local = self.local_engine_versions()
        result: dict[str, str] = {}

        # yt-dlp
        entry = self._engine_entry(engines, "yt-dlp")
        remote = str(entry.get("version", "") or "")
        url = str(entry.get("url", "") or "") or None
        sha = str(entry.get("sha256", "") or "") or None
        if not remote:
            remote = self.get_latest_ytdlp_version() or ""
        if not remote:
            result["yt-dlp"] = "sin datos"
        elif remote == local.get("yt-dlp"):
            result["yt-dlp"] = "sin cambios"
        else:
            try:
                result["yt-dlp"] = self.update_ytdlp(progress, remote, url, sha)
            except Exception as e:
                log.error(f"Error actualizando yt-dlp: {e}")
                result["yt-dlp"] = f"error: {e}"

        # ffmpeg
        entry = self._engine_entry(engines, "ffmpeg")
        remote = str(entry.get("version", "") or "")
        url = str(entry.get("url", "") or "") or None
        sha = str(entry.get("sha256", "") or "") or None
        if not remote or not url:
            latest_ver, latest_url = self.get_latest_ffmpeg_version()
            remote = remote or (latest_ver or "")
            url = url or latest_url
        if not remote:
            result["ffmpeg"] = "sin datos"
        elif remote == local.get("ffmpeg"):
            result["ffmpeg"] = "sin cambios"
        elif not url:
            result["ffmpeg"] = "sin URL de descarga"
        else:
            try:
                result["ffmpeg"] = self.update_ffmpeg(progress, url, sha, remote)
            except Exception as e:
                log.error(f"Error actualizando ffmpeg: {e}")
                result["ffmpeg"] = f"error: {e}"

        return result

    def update_all_engines(self, progress: ProgressCB | None = None) -> dict[str, str]:
        result = {}
        try:
            result["yt-dlp"] = self.update_ytdlp(progress)
        except Exception as e:
            log.error(f"Error actualizando yt-dlp: {e}")
            result["yt-dlp"] = f"error: {e}"
        try:
            result["ffmpeg"] = self.update_ffmpeg(progress)
        except Exception as e:
            log.error(f"Error actualizando ffmpeg: {e}")
            result["ffmpeg"] = f"error: {e}"
        return result


def _safe_replace(src: Path, dst: Path):
    if dst.exists():
        backup = dst.with_suffix(dst.suffix + ".bak")
        try:
            if backup.exists():
                backup.unlink()
            dst.rename(backup)
        except OSError:
            pass
    shutil.move(str(src), str(dst))


def _safe_replace_bytes(data: bytes, dst: Path):
    backup = dst.with_suffix(dst.suffix + ".bak")
    try:
        if dst.exists():
            if backup.exists():
                backup.unlink()
            dst.rename(backup)
    except OSError:
        pass
    dst.write_bytes(data)


def _newer(remote: str, local: str) -> bool:
    def parts(v):
        return tuple(int(x) for x in (v or "0").split(".") if x.isdigit())
    try:
        return parts(remote) > parts(local)
    except Exception:
        return remote != local
