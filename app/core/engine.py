"""Motor de descarga: invoca yt-dlp como subproceso."""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from app.utils.paths import engines_dir
from app.core.profiles import DownloadProfile

ProgressCB = Callable[[dict], None]
LogCB = Callable[[str], None]


@dataclass
class TaskResult:
    ok: bool
    path: Path | None = None
    info: dict = field(default_factory=dict)
    error: str = ""
    # Ultimas lineas de yt-dlp para poder mostrar la causa real del fallo.
    details: str = ""


class Engine:
    def __init__(self):
        self.ytdlp = engines_dir() / "yt-dlp.exe"
        self.ffmpeg = engines_dir() / "ffmpeg.exe"
        # Limite global en KB/s; si es 0 se respeta el del perfil.
        self.speed_limit_kbps = 0

    def is_ready(self) -> tuple[bool, str]:
        if not self.ytdlp.exists():
            return False, "yt-dlp.exe no encontrado"
        if not self.ffmpeg.exists():
            return False, "ffmpeg.exe no encontrado"
        return True, "OK"

    def get_versions(self) -> dict[str, str]:
        v = {}
        for name, exe in [("yt-dlp", self.ytdlp), ("ffmpeg", self.ffmpeg)]:
            ver_file = exe.parent / f"{name}.version"
            if ver_file.exists():
                v[name] = ver_file.read_text(encoding="utf-8").strip()
            else:
                v[name] = "desconocida"
        return v

    def fetch_metadata(self, url: str, profile: DownloadProfile,
                       cancel: threading.Event | None = None) -> dict:
        """Obtiene titulo y miniatura con ``yt-dlp --dump-single-json``.

        Pensado para correr en un hilo aparte: cualquier fallo devuelve ``{}``
        para no afectar a la descarga real.
        """
        if not self.ytdlp.exists():
            return {}
        cmd = self._build_meta_cmd(url, profile)
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except Exception:
            return {}

        try:
            out, _ = proc.communicate(timeout=25)
        except subprocess.TimeoutExpired:
            proc.kill()
            try:
                proc.communicate(timeout=5)
            except Exception:
                pass
            return {}

        if cancel is not None and cancel.is_set():
            return {}
        if proc.returncode != 0 or not out.strip():
            return {}

        try:
            data = json.loads(out)
        except Exception:
            return {}

        if isinstance(data, dict) and data.get("entries"):
            entries = [e for e in data["entries"] if isinstance(e, dict)]
            if entries:
                data = entries[0]
        if not isinstance(data, dict):
            return {}

        return {
            "title": data.get("title") or "",
            "thumbnail": data.get("thumbnail") or "",
            "uploader": data.get("uploader") or data.get("channel") or "",
            "duration": data.get("duration") or 0,
            "webpage_url": data.get("webpage_url") or url,
        }

    def download(self, url: str, profile: DownloadProfile,
                 progress: ProgressCB, log: LogCB,
                 cancel: threading.Event) -> TaskResult:
        # yt-dlp escribe aqui la ruta final real (tras convertir/renombrar).
        record = Path(tempfile.gettempdir()) / f"musicadl-{uuid.uuid4().hex}.path"
        cmd = self._build_cmd(url, profile, record)
        log(f"[engine] {' '.join(cmd[:8])}...")

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
        except Exception as e:
            return TaskResult(ok=False, error=str(e), details=str(e))

        last_output: Path | None = None
        out_dir = Path(profile.output_dir) if profile.output_dir else None
        started_at = time.time()
        # yt-dlp mezcla stderr en stdout; guardamos las ultimas lineas utiles.
        tail: deque[str] = deque(maxlen=80)

        def reader():
            nonlocal last_output
            assert proc.stdout
            for line in proc.stdout:
                if cancel.is_set():
                    proc.terminate()
                    return
                line = line.rstrip()
                if not line:
                    continue
                if line.startswith("[download]"):
                    path = _parse_download_path(line)
                    if path is not None:
                        last_output = path
                    if "has already been downloaded" in line:
                        progress({"phase": "descargando", "percent": 100.0})
                    elif path is None:
                        progress(_parse_dl_progress(line))
                elif line.startswith(("[Merger]", "[ExtractAudio]", "[Metadata]", "[Thumbnails]")):
                    progress({"phase": "procesando", "msg": line})
                else:
                    log(line)
                    tail.append(line)

        t = threading.Thread(target=reader, daemon=True)
        t.start()
        # La cancelacion no depende de que yt-dlp escriba una linea.
        threading.Thread(
            target=_terminate_on_cancel, args=(proc, cancel), daemon=True
        ).start()
        proc.wait()
        t.join()

        final_from_record = _read_recorded_path(record)
        try:
            record.unlink(missing_ok=True)
        except OSError:
            pass

        details = "\n".join(tail)
        if cancel.is_set():
            return TaskResult(ok=False, error="cancelado", details=details)
        if proc.returncode != 0:
            return TaskResult(
                ok=False,
                error=f"codigo de salida {proc.returncode}",
                details=details,
            )

        found = None
        if final_from_record and final_from_record.exists():
            found = final_from_record
        if found is None and last_output and last_output.exists():
            found = last_output
        if found is None and last_output and profile.extract_audio:
            # La conversion cambia la extension: foo.webm -> foo.mp3.
            converted = last_output.with_suffix(f".{profile.audio_format}")
            if converted.exists():
                found = converted
        if found is None and out_dir and out_dir.exists():
            # Solo aceptamos un unico archivo nuevo. Con dos descargas en
            # paralelo, elegir "el mas reciente" puede abrir la cancion de
            # otra tarea.
            candidates: list[Path] = []
            for f in out_dir.rglob("*"):
                try:
                    if f.is_file() and f.stat().st_mtime >= started_at - 2:
                        candidates.append(f)
                except OSError:
                    continue
            if len(candidates) == 1:
                found = candidates[0]

        return TaskResult(ok=True, path=found)

    def _build_cmd(self, url: str, p: DownloadProfile,
                   record_path: Path | None = None) -> list[str]:
        out_dir = p.output_dir or str(Path.home() / "Music" / "MusicaDL")
        cmd = [
            str(self.ytdlp),
            "--ffmpeg-location", str(self.ffmpeg.parent),
            "--no-playlist" if not p.include_playlist else "--yes-playlist",
            "-f", p.format_selector,
            "-o", str(Path(out_dir) / p.filename_template),
            "--windows-filenames",
            "--retries", str(p.retries),
            "--fragment-retries", str(p.retries),
            "-N", str(p.fragments),
            "--socket-timeout", "30",
        ]
        if record_path is not None:
            cmd += [
                "--no-simulate",
                "--no-quiet",
                "--print-to-file", "after_move:filepath", str(record_path),
            ]
        # El limite global (Ajustes) tiene prioridad sobre el del perfil.
        rate_limit = (p.rate_limit or "").strip()
        try:
            global_limit = int(self.speed_limit_kbps)
        except (TypeError, ValueError):
            global_limit = 0
        if global_limit > 0:
            rate_limit = f"{global_limit}K"
        if rate_limit:
            cmd += ["--limit-rate", rate_limit]
        if p.extract_audio:
            cmd += ["-x", "--audio-format", p.audio_format]
            if p.audio_quality:
                cmd += ["--audio-quality", p.audio_quality]
        if p.embed_thumbnail:
            cmd += ["--embed-thumbnail"]
        if p.embed_metadata:
            cmd += ["--embed-metadata"]
        if p.embed_subs and p.subs_langs:
            cmd += ["--embed-subs", "--sub-langs", p.subs_langs]
        if p.sponsorblock and p.sponsorblock_categories:
            cmd += ["--sponsorblock-mark", ",".join(p.sponsorblock_categories)]
        if p.cookies_from_browser:
            cmd += ["--cookies-from-browser", p.cookies_from_browser]
        if p.proxy:
            cmd += ["--proxy", p.proxy]
        if p.geo_bypass_country:
            cmd += ["--geo-bypass-country", p.geo_bypass_country]
        if p.extra_args:
            cmd += p.extra_args
        cmd.append(url)
        return cmd

    def _build_meta_cmd(self, url: str, p: DownloadProfile) -> list[str]:
        """Comando ligero para leer metadatos sin descargar el medio."""
        cmd = [
            str(self.ytdlp),
            "--dump-single-json",
            "--skip-download",
            "--no-warnings",
            "--no-playlist" if not p.include_playlist else "--yes-playlist",
            "--socket-timeout", "15",
            "--retries", "1",
        ]
        if p.cookies_from_browser:
            cmd += ["--cookies-from-browser", p.cookies_from_browser]
        if p.proxy:
            cmd += ["--proxy", p.proxy]
        if p.geo_bypass_country:
            cmd += ["--geo-bypass-country", p.geo_bypass_country]
        cmd.append(url)
        return cmd


def _parse_download_path(line: str) -> Path | None:
    """Ruta final que anuncia yt-dlp en sus lineas ``[download]``.

    Cubre el destino antes de convertir y el caso "ya estaba descargado",
    donde yt-dlp no dispara ``after_move``.
    """
    if "Destination:" in line:
        m = re.search(r"Destination:\s*(.+)$", line)
        if m:
            return Path(m.group(1).strip().strip('"'))
    if "has already been downloaded" in line:
        m = re.search(
            r"^\[download\]\s+(.+?)\s+has already been downloaded", line
        )
        if m:
            return Path(m.group(1).strip().strip('"'))
    return None


def _terminate_on_cancel(proc: subprocess.Popen, cancel: threading.Event) -> None:
    """Termina yt-dlp/ffmpeg en cuanto se cancela, aunque no imprima nada."""
    while proc.poll() is None:
        if not cancel.wait(0.2):
            continue
        try:
            proc.terminate()
        except OSError:
            pass
        try:
            proc.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except OSError:
                pass
        return


def _read_recorded_path(path: Path) -> Path | None:
    """Lee la ultima ruta escrita por ``--print-to-file after_move:filepath``."""
    try:
        lines = [line.strip().strip('"') for line in
                 path.read_text(encoding="utf-8", errors="replace").splitlines()]
    except OSError:
        return None
    for line in reversed(lines):
        if line:
            candidate = Path(line)
            if candidate.exists():
                return candidate
    return None


def _parse_dl_progress(line: str) -> dict:
    m = re.search(
        r"(\d+\.?\d*)%\s+of\s+~?(\d+\.?\d*\w+)\s+at\s+(\S+)\s+ETA\s+(\S+)",
        line,
    )
    if m:
        return {
            "phase": "descargando",
            "percent": float(m.group(1)),
            "total": m.group(2),
            "speed": m.group(3),
            "eta": m.group(4),
        }
    m2 = re.search(r"(\d+\.?\d*)%", line)
    if m2:
        return {"phase": "descargando", "percent": float(m2.group(1))}
    return {"phase": "descargando", "msg": line}
