"""Cola de descargas con workers en paralelo y persistencia en disco."""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from copy import deepcopy
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from queue import Empty, Queue
from typing import Callable

from app.core.engine import Engine, TaskResult
from app.core.profiles import DownloadProfile
from app.utils.paths import data_dir

try:
    from app.utils.notify import notify
except Exception:  # las notificaciones nunca deben romper la cola
    def notify(title: str, message: str) -> None:  # type: ignore
        return None


class Status(str, Enum):
    QUEUED = "en cola"
    DOWNLOADING = "descargando"
    PROCESSING = "procesando"
    DONE = "completado"
    ERROR = "error"
    CANCELLED = "cancelado"


@dataclass
class Task:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    url: str = ""
    title: str = ""
    profile_name: str = ""
    profile: DownloadProfile | None = None
    status: Status = Status.QUEUED
    progress: float = 0.0
    speed: str = ""
    eta: str = ""
    total: str = ""
    error: str = ""
    output_path: str = ""
    thumbnail_url: str = ""
    cancel_event: threading.Event = field(default_factory=threading.Event)
    # Evita encolar dos veces la misma tarea (reintentos / restauracion).
    in_queue: bool = False
    # Salida reciente de yt-dlp; se muestra en el dialogo de detalle.
    details: str = ""


_FINISHED = (Status.DONE, Status.ERROR, Status.CANCELLED)


class DownloadQueue:
    def __init__(self, engine: Engine, max_workers: int = 2,
                 profile_store=None, queue_path: Path | None = None):
        self.engine = engine
        try:
            self.max_workers = max(1, min(16, int(max_workers)))
        except (TypeError, ValueError):
            self.max_workers = 2
        self.profile_store = profile_store
        self.tasks: dict[str, Task] = {}
        self._queue: Queue[str | None] = Queue()
        self._workers: list[threading.Thread] = []
        self._retire = 0
        self._listeners: list[Callable[[Task], None]] = []
        self._running = False
        self._lock = threading.RLock()
        self._restored = False
        self.queue_path: Path = queue_path or (data_dir() / "queue.json")
        # La ventana principal los sobrescribe para respetar los ajustes.
        self.notify_enabled: Callable[[], bool] = lambda: True
        # Devuelve el proxy global (o "") para perfiles sin proxy propio.
        self.proxy_provider: Callable[[], str] = lambda: ""
        # Devuelve True si hay que abrir la carpeta al terminar una descarga.
        self.open_folder_provider: Callable[[], bool] = lambda: False

    # ------------------------------------------------------------------ API
    def subscribe(self, cb: Callable[[Task], None]):
        self._listeners.append(cb)

    def _notify(self, task: Task):
        for cb in self._listeners:
            try:
                cb(task)
            except Exception:
                pass

    def add(self, url: str, profile: DownloadProfile) -> Task:
        task = Task(url=url, profile=profile, profile_name=profile.name,
                    in_queue=True)
        with self._lock:
            self.tasks[task.id] = task
            self._queue.put(task.id)
        self._notify(task)
        self._save()
        return task

    def cancel(self, task_id: str):
        with self._lock:
            task = self.tasks.get(task_id)
            if task and task.status in (Status.QUEUED, Status.DOWNLOADING,
                                        Status.PROCESSING):
                task.cancel_event.set()
                task.status = Status.CANCELLED
            else:
                task = None
        if task:
            self._notify(task)
            self._save()

    def remove(self, task_id: str):
        self.cancel(task_id)
        with self._lock:
            self.tasks.pop(task_id, None)
        self._save()

    def clear_finished(self):
        with self._lock:
            to_remove = [tid for tid, t in self.tasks.items()
                         if t.status in _FINISHED]
            for tid in to_remove:
                self.tasks.pop(tid, None)
        self._save()

    def retry(self, task_id: str) -> bool:
        """Vuelve a encolar una tarea terminada o fallida."""
        with self._lock:
            task = self.tasks.get(task_id)
            if task is None or task.status not in _FINISHED:
                return False
            task.cancel_event = threading.Event()
            task.status = Status.QUEUED
            task.progress = 0.0
            task.speed = ""
            task.eta = ""
            task.error = ""
            task.details = ""
            task.output_path = ""
            if not task.in_queue:
                task.in_queue = True
                self._queue.put(task.id)
        self._notify(task)
        self._save()
        return True

    # -------------------------------------------------------- persistencia
    def _serialize_task(self, task: Task) -> dict:
        return {
            "url": task.url,
            "title": task.title,
            "profile_name": task.profile_name,
            "output_dir": task.profile.output_dir if task.profile else "",
            "status": task.status.value,
            "progress": round(task.progress, 2),
        }

    def _save(self):
        """Serializa la cola de forma atomica. Nunca lanza excepciones."""
        with self._lock:
            payload = {
                "version": 1,
                "tasks": [self._serialize_task(t) for t in self.tasks.values()],
            }
            tmp = self.queue_path.with_suffix(self.queue_path.suffix + ".tmp")
            try:
                self.queue_path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(
                    json.dumps(payload, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
                os.replace(tmp, self.queue_path)
            except Exception:
                try:
                    tmp.unlink(missing_ok=True)
                except Exception:
                    pass

    def _resolve_profile(self, name: str) -> DownloadProfile | None:
        if self.profile_store is not None:
            try:
                if name:
                    profile = self.profile_store.get(name)
                    if profile:
                        return profile
                names = self.profile_store.list_names()
                if names:
                    return self.profile_store.get(names[0])
            except Exception:
                pass
        # Sin ProfileStore (tests / uso aislado): perfil generico.
        return DownloadProfile(name=name or "Restaurado")

    @staticmethod
    def _is_finished(status) -> bool:
        if isinstance(status, Status):
            return status in _FINISHED
        if isinstance(status, str):
            if status in {s.value for s in _FINISHED}:
                return True
            return status.upper() in {"DONE", "ERROR", "CANCELLED"}
        return False

    def restore(self) -> int:
        """Restaura tareas pendientes desde queue.json (una sola vez)."""
        with self._lock:
            if self._restored:
                return 0
            self._restored = True

        if not self.queue_path.exists():
            return 0
        try:
            data = json.loads(self.queue_path.read_text(encoding="utf-8"))
        except Exception:
            return 0

        entries = data.get("tasks", []) if isinstance(data, dict) else data
        if not isinstance(entries, list):
            return 0

        restored: list[Task] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            url = str(entry.get("url", "")).strip()
            if not url or self._is_finished(entry.get("status")):
                continue
            profile_name = str(entry.get("profile_name", "") or "")
            profile = self._resolve_profile(profile_name)
            if profile is None:
                continue
            saved_output = str(entry.get("output_dir", "") or "")
            if saved_output:
                profile = deepcopy(profile)
                profile.output_dir = saved_output
            task = Task(
                url=url,
                title=str(entry.get("title", "") or ""),
                profile=profile,
                profile_name=profile.name or profile_name,
            )
            # Toda tarea restaurada vuelve a la cola como pendiente.
            task.status = Status.QUEUED
            task.progress = 0.0
            task.in_queue = True
            with self._lock:
                self.tasks[task.id] = task
                self._queue.put(task.id)
            restored.append(task)

        for task in restored:
            self._notify(task)
        # Deja en disco solo lo pendiente para no re-restaurar tareas acabadas.
        self._save()
        return len(restored)

    # ------------------------------------------------------------- workers
    def start(self):
        with self._lock:
            if self._running:
                return
            self._running = True
            self._workers = [t for t in self._workers if t.is_alive()]
            while len(self._workers) < self.max_workers:
                self._spawn_worker()

    def _spawn_worker(self):
        t = threading.Thread(target=self._worker, daemon=True)
        t.start()
        self._workers.append(t)

    def set_max_workers(self, n: int):
        """Ajusta el numero de workers en caliente (1..16)."""
        try:
            n = int(n)
        except (TypeError, ValueError):
            return
        n = max(1, min(16, n))
        with self._lock:
            self.max_workers = n
            if not self._running:
                return
            self._workers = [t for t in self._workers if t.is_alive()]
            alive = len(self._workers)
            if n > alive:
                # Cancelar cualquier retirada pendiente antes de ampliar.
                self._retire = 0
                while len(self._workers) < n:
                    self._spawn_worker()
            elif n < alive:
                # Los workers comprueban este contador al quedar libres.
                self._retire = alive - n

    def stop(self, grace: float = 2.0):
        """Detiene los workers y los procesos de descarga sin perder la cola.

        Las tareas activas quedan como pendientes para la proxima ejecucion.
        """
        with self._lock:
            self._running = False
            self._retire = 0
            workers = list(self._workers)
            active = (Status.QUEUED, Status.DOWNLOADING, Status.PROCESSING)
            for task in self.tasks.values():
                if task.status in active:
                    task.cancel_event.set()
        self._save()

        deadline = time.monotonic() + max(0.0, grace)
        for worker in workers:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            worker.join(timeout=remaining)
        self._save()

    def _worker(self):
        while True:
            with self._lock:
                if not self._running:
                    break
                if self._retire > 0:
                    self._retire -= 1
                    break
            try:
                task_id = self._queue.get(timeout=0.25)
            except Empty:
                continue
            if task_id is None:
                break
            if not self._running:
                continue
            with self._lock:
                task = self.tasks.get(task_id)
                if task is not None:
                    task.in_queue = False
            if not task or task.cancel_event.is_set():
                continue
            self._process(task)

    def _fetch_metadata(self, task: Task):
        """Obtiene titulo/miniatura en segundo plano, sin frenar la descarga."""
        if task.profile is None:
            return
        try:
            meta = self.engine.fetch_metadata(
                task.url, task.profile, task.cancel_event
            )
        except Exception:
            return
        if not meta or task.cancel_event.is_set():
            return
        # La tarea pudo eliminarse mientras se consultaban los metadatos.
        with self._lock:
            if self.tasks.get(task.id) is not task:
                return

        changed = False
        thumbnail = str(meta.get("thumbnail", "") or "")
        title = str(meta.get("title", "") or "")
        if thumbnail and task.thumbnail_url != thumbnail:
            task.thumbnail_url = thumbnail
            changed = True
        if title and not task.title and task.status not in _FINISHED:
            task.title = title
            changed = True
        if changed:
            self._notify(task)
            self._save()

    def _effective_profile(self, profile: DownloadProfile) -> DownloadProfile:
        """Aplica el proxy global solo si el perfil no define uno propio."""
        try:
            provider = self.proxy_provider
            proxy = provider() if callable(provider) else ""
        except Exception:
            proxy = ""
        proxy = (proxy or "").strip()
        if proxy and not (profile.proxy or "").strip():
            profile = deepcopy(profile)
            profile.proxy = proxy
        return profile

    def _open_output_folder(self, task: Task) -> None:
        try:
            provider = self.open_folder_provider
            enabled = provider() if callable(provider) else False
        except Exception:
            enabled = False
        if not enabled:
            return
        folder = ""
        if task.output_path:
            folder = str(Path(task.output_path).parent)
        if not folder and task.profile is not None:
            folder = task.profile.output_dir or ""
        if not folder:
            return
        try:
            os.startfile(folder)
        except Exception:
            pass

    def _process(self, task: Task):
        if task.profile is None:
            task.status = Status.ERROR
            task.error = "perfil no disponible"
            self._notify(task)
            self._save()
            return

        task.profile = self._effective_profile(task.profile)

        task.status = Status.DOWNLOADING
        self._notify(task)
        self._save()

        threading.Thread(
            target=self._fetch_metadata, args=(task,), daemon=True
        ).start()

        last_save = [0.0]

        def progress(d):
            task.progress = d.get("percent", task.progress)
            task.speed = d.get("speed", "")
            task.eta = d.get("eta", "")
            task.total = d.get("total", "")
            if d.get("phase") == "procesando":
                task.status = Status.PROCESSING
            self._notify(task)
            # Persistir el avance como maximo cada 3 s para no saturar el disco.
            now = time.monotonic()
            if now - last_save[0] >= 3.0:
                last_save[0] = now
                self._save()

        def log(msg):
            pass

        result: TaskResult = self.engine.download(
            task.url, task.profile, progress, log, task.cancel_event
        )

        if task.cancel_event.is_set():
            task.details = ""
            if self._running:
                task.status = Status.CANCELLED
            else:
                # Cierre de la app: se reanuda en la proxima ejecucion.
                task.status = Status.QUEUED
                task.progress = 0.0
                task.error = ""
        elif result.ok:
            task.status = Status.DONE
            task.details = ""
            task.output_path = str(result.path) if result.path else ""
            task.progress = 100.0
            if result.path:
                task.title = task.title or result.path.stem
            else:
                task.title = task.title or task.url
        else:
            task.status = Status.ERROR
            task.error = result.error
            task.details = result.details
        self._notify(task)
        self._save()

        if task.status == Status.DONE:
            self._open_output_folder(task)
            try:
                enabled = self.notify_enabled
                if callable(enabled):
                    enabled = enabled()
                if enabled:
                    notify("Descarga completada", task.title or task.url)
            except Exception:
                pass
