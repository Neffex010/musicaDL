"""Instancia unica: evita que dos ventanas compartan la misma cola.

La primera instancia crea un mutex con nombre (Windows) y escucha en un
socket local. Las siguientes envian sus URLs a la ventana ya abierta y salen.
"""
from __future__ import annotations

import ctypes
import json
import os
import socket
import threading
from typing import Callable

HOST = "127.0.0.1"
PORT = 47823
MUTEX_NAME = "MusicaDL.SingleInstance.Mutex"

Callback = Callable[[list[str], bool], None]


class SingleInstance:
    def __init__(self, port: int = PORT, mutex_name: str = MUTEX_NAME):
        self.port = port
        self.mutex_name = mutex_name
        self._mutex = None
        self._kernel32 = None
        self._server: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._callback: Callback | None = None
        self._stop = threading.Event()
        self.owner = False

    # ------------------------------------------------------------- adquisicion
    def acquire(self) -> bool:
        """True si somos la primera instancia."""
        if os.name == "nt":
            try:
                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                handle = kernel32.CreateMutexW(None, False, self.mutex_name)
                if not handle:
                    return False
                if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
                    kernel32.CloseHandle(handle)
                    return False
                self._kernel32 = kernel32
                self._mutex = handle
            except Exception:
                self._mutex = None

        try:
            server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            server.bind((HOST, self.port))
            server.listen(5)
            server.settimeout(0.5)
            self._server = server
            self.owner = True
            return True
        except OSError:
            self._close_mutex()
            return False

    # --------------------------------------------------------------- escucha
    def start(self, callback: Callback):
        if self._server is None:
            return
        self._callback = callback
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        while not self._stop.is_set():
            try:
                conn, _addr = self._server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.settimeout(2)
                chunks = []
                while True:
                    data = conn.recv(65536)
                    if not data:
                        break
                    chunks.append(data)
                    if sum(len(c) for c in chunks) > 1_000_000:
                        break
                raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
                urls, focus = self._parse(raw)
                if self._callback is not None and (urls or focus):
                    self._callback(urls, focus)
                try:
                    conn.sendall(b"OK")
                except OSError:
                    pass
            except Exception:
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

    @staticmethod
    def _parse(raw: str) -> tuple[list[str], bool]:
        if not raw:
            return [], False
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                urls = data.get("urls") or []
                urls = [str(u).strip() for u in urls if str(u).strip()]
                return urls, bool(data.get("focus", bool(urls)))
        except ValueError:
            pass
        urls = [line.strip() for line in raw.splitlines() if line.strip()]
        return urls, bool(urls)

    # ------------------------------------------------------------- cliente
    def send_to_existing(self, urls: list[str] | None = None,
                         focus: bool = True) -> bool:
        payload = json.dumps({
            "urls": [u for u in (urls or []) if u],
            "focus": focus,
        })
        try:
            with socket.create_connection((HOST, self.port), timeout=2) as sock:
                sock.sendall(payload.encode("utf-8"))
                try:
                    sock.shutdown(socket.SHUT_WR)
                except OSError:
                    pass
                sock.settimeout(2)
                response = sock.recv(2)
            return response == b"OK"
        except OSError:
            return False

    # --------------------------------------------------------------- cierre
    def _close_mutex(self):
        if self._kernel32 is not None and self._mutex:
            try:
                self._kernel32.CloseHandle(self._mutex)
            except Exception:
                pass
        self._mutex = None

    def close(self):
        self._stop.set()
        if self._server is not None:
            try:
                self._server.close()
            except OSError:
                pass
            self._server = None
        self._close_mutex()
