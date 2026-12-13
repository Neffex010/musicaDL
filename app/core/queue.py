"""Cola de descargas con workers en paralelo y persistencia en disco."""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from collections import deque
from copy import deepcopy
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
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
    PAUSED = "en pausa"
    RETRYING = "reintentando"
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
    # Marca de tiempo para ordenar el historial entre sesiones.
    created_at: float = field(default_factory=time.time)
    # Pausa pedida por el usuario: el motor se detiene y la tarea no se pierde.
    pause_requested: bool = False
    # True mientras un worker trabaja en esta tarea.
    running: bool = False
    # Reanudar en cuanto el proceso pausado termine de cerrarse.
    resume_requested: bool = False
    # Intentos fallidos y espera hasta el siguiente reintento automatico.
    attempts: int = 0
    retry_at: float = 0.0
    retry_pending: bool = False
    cancel_event: threading.Event = field(default_factory=threading.Event)
    # Evita encolar dos veces la misma tarea (reintentos / restauracion).
    in_queue: bool = False
    # Salida reciente de yt-dlp; se muestra en el dialogo de detalle.
    details: str = ""


_FINISHED = (Status.DONE, Status.ERROR, Status.CANCELLED)
_ACTIVE = (Status.QUEUED, Status.DOWNLOADING, Status.PROCESSING,
           Status.PAUSED, Status.RETRYING)
# Errores que no mejoran reintentando (motores ausentes, perfil roto, etc.).
_PERMANENT_ERRORS = ("no encontrado", "perfil no disponible", "cancelado",
                     "no es una url")
# Cuantas tareas terminadas se conservan en disco para el historial.
HISTORY_LIMIT = 300


class DownloadQueue:
    def __init__(self, engine: Engine, max_workers: int = 2,
                 profile_store=None, queue_path: Path | None = None,
                 auto_retry: bool = True, retry_attempts: int = 3,
                 retry_delay: int = 15):
        self.engine = engine
        try:
            self.max_workers = max(1, min(16, int(max_workers)))
        except (TypeError, ValueError):
            self.max_workers = 2
        # Reintento automatico de fallos temporales (red, cortes, timeouts).
        self.auto_retry = bool(auto_retry)
        try:
            self.retry_attempts = max(0, min(10, int(retry_attempts)))
        except (TypeError, ValueError):
            self.retry_attempts = 3
        try:
            self.retry_delay = max(1, min(600, int(retry_delay)))
        except (TypeError, ValueError):
            self.retry_delay = 15
        self._retry_timers: dict[str, threading.Timer] = {}
        self.profile_store = profile_store
        self.tasks: dict[str, Task] = {}
        # Orden real de espera: permite reordenar sin reconstruir la cola.
        self._pending: deque[str] = deque()
        self._workers: list[threading.Thread] = []
        self._retire = 0
        self._listeners: list[Callable[[Task], None]] = []
        self._running = False
        self._lock = threading.RLock()
        # Despierta a los workers en cuanto entra trabajo nuevo.
        self._cond = threading.Condition(self._lock)
        self._restored = False
        self.queue_path: Path = queue_path or (data_dir() / "queue.json")
        # La ventana principal los sobrescribe para respetar los ajustes.
        self.notify_enabled: Callable[[], bool] = lambda: True
        # Devuelve el proxy global (o "") para perfiles sin proxy propio.
        self.proxy_provider: Callable[[], str] = lambda: ""
        # Devuelve True si hay que abrir la carpeta al terminar una descarga.
        self.open_folder_provider: Callable[[], bool] = lambda: False

    # ------------------------------------------------------------ espera
    def _enqueue_locked(self, task: Task) -> None:
        """Mete la tarea al final de la espera. Requiere el lock tomado."""
        if task.in_queue:
            return
        task.in_queue = True
        self._pending.append(task.id)
        self._cond.notify()

    def _dequeue_locked(self, task_id: str) -> bool:
        """Saca una tarea de la espera. Requiere el lock tomado."""
        try:
            self._pending.remove(task_id)
        except ValueError:
            return False
        task = self.tasks.get(task_id)
        if task is not None:
            task.in_queue = False
        return True

    def pending_ids(self) -> list[str]:
        """Ids en orden de espera (sin incluir descargas en curso)."""
        with self._lock:
            return [
                tid for tid in self._pending
                if (task := self.tasks.get(tid)) is not None
                and task.in_queue and task.status == Status.QUEUED
            ]

    def find_active(self, url: str) -> Task | None:
        """Tarea activa o en pausa con la misma URL, si existe."""
        url = (url or "").strip()
        if not url:
            return None
        with self._lock:
            for task in self.tasks.values():
                if task.status in _ACTIVE and task.url.strip() == url:
                    return task
        return None

    # ------------------------------------------------------------ reintentos
    def _cancel_retry_timer_locked(self, task_id: str) -> None:
        """Cancela la espera de reintento. Requiere el lock tomado."""
        timer = self._retry_timers.pop(task_id, None)
        if timer is not None:
            timer.cancel()

    def _can_retry(self, task: Task) -> bool:
        if not self.auto_retry or task.attempts > self.retry_attempts:
            return False
        text = (task.error or "").lower()
        return not any(marker in text for marker in _PERMANENT_ERRORS)

    def _schedule_retry(self, task: Task) -> bool:
        """Deja la tarea esperando y la reencola tras ``retry_delay`` segundos."""
        with self._lock:
            self._cancel_retry_timer_locked(task.id)
            delay = self.retry_delay
            timer = threading.Timer(delay, self._retry_task, args=(task.id,))
            timer.daemon = True
            task.retry_pending = True
            task.retry_at = time.time() + delay
            self._retry_timers[task.id] = timer
        timer.start()
        return True

    def _retry_task(self, task_id: str) -> None:
        with self._lock:
            self._retry_timers.pop(task_id, None)
            task = self.tasks.get(task_id)
            if (task is None or not self._running
                    or task.status != Status.RETRYING):
                if task is not None:
                    task.retry_pending = False
                return
            task.retry_pending = False
            task.retry_at = 0.0
            task.cancel_event = threading.Event()
            task.pause_requested = False
            task.status = Status.QUEUED
            self._enqueue_locked(task)
        self._notify(task)
        self._save()

    def retry_now(self, task_id: str) -> bool:
        """Adelanta un reintento que estaba esperando."""
        with self._lock:
            task = self.tasks.get(task_id)
            if task is None or task.status != Status.RETRYING:
                return False
            self._cancel_retry_timer_locked(task_id)
            task.retry_pending = False
            task.retry_at = 0.0
            task.cancel_event = threading.Event()
            task.pause_requested = False
            task.status = Status.QUEUED
            self._enqueue_locked(task)
        self._notify(task)
        self._save()
        return True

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
        task = Task(url=url, profile=profile, profile_name=profile.name)
        with self._lock:
            self.tasks[task.id] = task
            self._enqueue_locked(task)
        self._notify(task)
        self._save()
        return task

    def cancel(self, task_id: str):
        with self._lock:
            task = self.tasks.get(task_id)
            if task and task.status in _ACTIVE:
                task.cancel_event.set()
                task.pause_requested = False
                task.resume_requested = False
                task.retry_pending = False
                task.retry_at = 0.0
                self._cancel_retry_timer_locked(task_id)
                if task.status in (Status.QUEUED, Status.PAUSED):
                    self._dequeue_locked(task_id)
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
            self._dequeue_locked(task_id)
        self._save()

    def clear_finished(self):
        with self._lock:
            to_remove = [tid for tid, t in self.tasks.items()
                         if t.status in _FINISHED]
            for tid in to_remove:
                self.tasks.pop(tid, None)
                self._dequeue_locked(tid)
        self._save()

    def retry(self, task_id: str) -> bool:
        """Vuelve a encolar una tarea terminada o fallida."""
        with self._lock:
            task = self.tasks.get(task_id)
            if task is None or task.status not in _FINISHED:
                return False
            task.cancel_event = threading.Event()
            task.pause_requested = False
            task.resume_requested = False
            task.retry_pending = False
            task.retry_at = 0.0
            task.attempts = 0
            self._cancel_retry_timer_locked(task_id)
            task.status = Status.QUEUED
            task.progress = 0.0
            task.speed = ""
            task.eta = ""
            task.error = ""
            task.details = ""
            task.output_path = ""
            # Un reintento cuenta como nuevo: aparece arriba en el historial.
            task.created_at = time.time()
            self._enqueue_locked(task)
        self._notify(task)
        self._save()
        return True

    def pause(self, task_id: str) -> bool:
        """Pausa una tarea en espera o en curso conservando el progreso."""
        with self._lock:
            task = self.tasks.get(task_id)
            if task is None or task.status not in (
                Status.QUEUED, Status.DOWNLOADING, Status.PROCESSING,
                Status.RETRYING,
            ):
                return False
            task.pause_requested = True
            if task.status == Status.RETRYING:
                # Cancela la espera; al reanudar se encola al instante.
                self._cancel_retry_timer_locked(task_id)
                task.retry_pending = False
                task.retry_at = 0.0
            elif task.in_queue:
                self._dequeue_locked(task_id)
            else:
                # Ya la tomo un worker (o esta descargando): hay que pararla.
                task.cancel_event.set()
            task.status = Status.PAUSED
        self._notify(task)
        self._save()
        return True

    def resume(self, task_id: str) -> bool:
        """Reanuda una tarea pausada; yt-dlp continua el archivo parcial."""
        with self._lock:
            task = self.tasks.get(task_id)
            if task is None or task.status != Status.PAUSED:
                return False
            self._cancel_retry_timer_locked(task_id)
            task.retry_pending = False
            task.retry_at = 0.0
            if task.running:
                # El proceso anterior aun se esta cerrando: se encola al acabar.
                task.resume_requested = True
            else:
                task.cancel_event = threading.Event()
                task.pause_requested = False
                task.status = Status.QUEUED
                self._enqueue_locked(task)
        self._notify(task)
        self._save()
        return True

    def toggle_pause(self, task_id: str) -> bool:
        with self._lock:
            task = self.tasks.get(task_id)
            paused = task is not None and task.status == Status.PAUSED
        return self.resume(task_id) if paused else self.pause(task_id)

    def move(self, task_id: str, offset: int) -> bool:
        """Mueve una tarea en espera ``offset`` posiciones (-1 arriba)."""
        if offset == 0:
            return False
        step = 1 if offset > 0 else -1
        with self._lock:
            task = self.tasks.get(task_id)
            if task is None or task.status != Status.QUEUED or not task.in_queue:
                return False
            try:
                index = self._pending.index(task_id)
            except ValueError:
                return False
            target = index + step
            if target < 0 or target >= len(self._pending):
                return False
            self._pending[index], self._pending[target] = (
                self._pending[target], self._pending[index],
            )
        self._save()
        return True

    # -------------------------------------------------------- persistencia
    def _serialize_task(self, task: Task) -> dict:
        return {
            "id": task.id,
            "url": task.url,
            "title": task.title,
            "profile_name": task.profile_name,
            "output_dir": task.profile.output_dir if task.profile else "",
            "status": task.status.value,
            "progress": round(task.progress, 2),
            "output_path": task.output_path,
            "error": task.error,
            # El detalle puede ser enorme; basta con lo ultimo para diagnosticar.
            "details": (task.details or "")[-4000:],
            "thumbnail_url": task.thumbnail_url,
            "created_at": task.created_at,
            "attempts": task.attempts,
        }

    def _save(self):
        """Serializa la cola y el historial de forma atomica.

        Conserva solo las ``HISTORY_LIMIT`` tareas terminadas mas recientes
        para que el archivo no crezca sin limite. Nunca lanza excepciones.
        """
        with self._lock:
            finished = [t for t in self.tasks.values()
                        if t.status in _FINISHED]
            overflow = max(0, len(finished) - HISTORY_LIMIT)
            dropped = {t.id for t in finished[:overflow]}
            payload = {
                "version": 2,
                # Orden real de espera, para respetarlo al reabrir la app.
                "pending": [tid for tid in self._pending
                            if tid in self.tasks],
                "tasks": [self._serialize_task(t)
                          for t in self.tasks.values()
                          if t.id not in dropped],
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
    def _status_from(value) -> Status:
        """Convierte el estado guardado (texto o enum) en un ``Status``."""
        if isinstance(value, Status):
            return value
        text = str(value or "").strip()
        for status in Status:
            if text.lower() in (status.value.lower(), status.name.lower()):
                return status
        return Status.QUEUED

    def restore(self) -> int:
        """Restaura la cola y el historial desde queue.json (una sola vez).

        Devuelve cuantas tareas se cargaron. Las terminadas se muestran como
        historial y no se vuelven a descargar; las pendientes se encolan.
        """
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
        saved_order = data.get("pending", []) if isinstance(data, dict) else []
        if not isinstance(saved_order, list):
            saved_order = []

        restored: list[Task] = []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            url = str(entry.get("url", "")).strip()
            if not url:
                continue
            profile_name = str(entry.get("profile_name", "") or "")
            profile = self._resolve_profile(profile_name)
            if profile is None:
                continue
            saved_output = str(entry.get("output_dir", "") or "")
            if saved_output:
                profile = deepcopy(profile)
                profile.output_dir = saved_output

            status = self._status_from(entry.get("status"))
            try:
                created_at = float(entry.get("created_at") or time.time())
            except (TypeError, ValueError):
                created_at = time.time()
            try:
                progress = float(entry.get("progress") or 0.0)
            except (TypeError, ValueError):
                progress = 0.0
            try:
                attempts = max(0, int(entry.get("attempts") or 0))
            except (TypeError, ValueError):
                attempts = 0

            task = Task(
                id=str(entry.get("id") or "") or uuid.uuid4().hex[:8],
                url=url,
                title=str(entry.get("title", "") or ""),
                profile=profile,
                profile_name=profile.name or profile_name,
                created_at=created_at,
                attempts=attempts,
            )
            task.output_path = str(entry.get("output_path", "") or "")
            task.error = str(entry.get("error", "") or "")
            task.details = str(entry.get("details", "") or "")
            task.thumbnail_url = str(entry.get("thumbnail_url", "") or "")

            if status in _FINISHED:
                task.status = status
                task.progress = 100.0 if status == Status.DONE else progress
            elif status == Status.PAUSED:
                task.status = Status.PAUSED
                task.progress = progress
            else:
                # Cualquier otro estado guardado vuelve a la cola.
                task.status = Status.QUEUED
                task.progress = 0.0

            with self._lock:
                self.tasks[task.id] = task
            restored.append(task)

        # Encola respetando el orden guardado; el resto, detras.
        with self._lock:
            order = [str(tid) for tid in saved_order]
            known = set(order)
            order += [tid for tid in self.tasks if tid not in known]
            for tid in order:
                task = self.tasks.get(tid)
                if task is not None and task.status == Status.QUEUED:
                    self._enqueue_locked(task)
        for task in restored:
            self._notify(task)
        self._save()
        return len(restored)

    # ------------------------------------------------------------- workers
    def start(self):
        with self._lock:
            if self._running:
                return
            self._running = True
            # Reactiva pendientes que quedaron marcadas al cerrar la app.
            for task in self.tasks.values():
                if task.status == Status.QUEUED:
                    task.cancel_event = threading.Event()
                    self._enqueue_locked(task)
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
                self._cond.notify_all()
            elif n < alive:
                # Los workers comprueban este contador al quedar libres.
                self._retire = alive - n
                self._cond.notify_all()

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
                if task.status == Status.RETRYING:
                    # Se reanuda al volver a abrir; no pierde el intento.
                    self._cancel_retry_timer_locked(task.id)
                    task.status = Status.QUEUED
                    task.retry_pending = False
                    task.retry_at = 0.0
                    task.cancel_event = threading.Event()
                elif task.status in active:
                    task.cancel_event.set()
            for timer in list(self._retry_timers.values()):
                timer.cancel()
            self._retry_timers.clear()
            self._cond.notify_all()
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
                while (self._running and self._retire == 0
                       and not self._pending):
                    self._cond.wait(timeout=0.25)
                if not self._running:
                    break
                if self._retire > 0:
                    self._retire -= 1
                    break
                if not self._pending:
                    continue
                task_id = self._pending.popleft()
                task = self.tasks.get(task_id)
                if task is not None:
                    task.in_queue = False
            if task is None:
                continue
            if task.status != Status.QUEUED or task.cancel_event.is_set():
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
        # Pudo pausarse/eliminarse entre el pop y este punto.
        if task.pause_requested:
            task.status = Status.PAUSED
            self._notify(task)
            self._save()
            return
        if task.cancel_event.is_set():
            return
        if task.profile is None:
            task.status = Status.ERROR
            task.error = "perfil no disponible"
            self._notify(task)
            self._save()
            return

        task.profile = self._effective_profile(task.profile)

        with self._lock:
            task.running = True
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
            if d.get("phase") == "procesando" and not task.pause_requested:
                task.status = Status.PROCESSING
            self._notify(task)
            # Persistir el avance como maximo cada 3 s para no saturar el disco.
            now = time.monotonic()
            if now - last_save[0] >= 3.0:
                last_save[0] = now
                self._save()

        def log(msg):
            pass

        try:
            result: TaskResult = self.engine.download(
                task.url, task.profile, progress, log, task.cancel_event
            )
        except Exception as exc:
            result = TaskResult(ok=False, error=str(exc), details=str(exc))

        if task.pause_requested:
            # El usuario pulso pausa: ni error ni cancelacion definitiva.
            task.status = Status.PAUSED
            task.details = ""
            task.speed = ""
            task.eta = ""
        elif task.cancel_event.is_set():
            task.details = ""
            if not self._running:
                # Cierre de la app: se reanuda en la proxima ejecucion.
                task.status = Status.QUEUED
                task.progress = 0.0
                task.error = ""
                task.cancel_event = threading.Event()
            else:
                task.status = Status.CANCELLED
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
            task.attempts += 1
            task.error = result.error
            task.details = result.details
            if self._can_retry(task):
                task.status = Status.RETRYING
                self._schedule_retry(task)
            else:
                task.status = Status.ERROR

        with self._lock:
            task.running = False
            if task.resume_requested:
                # Se pulso Reanudar mientras el proceso se cerraba.
                task.resume_requested = False
                task.pause_requested = False
                task.cancel_event = threading.Event()
                task.status = Status.QUEUED
                self._enqueue_locked(task)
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
