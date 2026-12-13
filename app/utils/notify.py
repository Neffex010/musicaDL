"""Notificaciones de escritorio para Windows.

Intenta, en este orden:
1. ``win10toast`` (si esta instalado).
2. Un toast nativo de Windows 10/11 mediante PowerShell + Windows.UI.Notifications.

Si ninguno funciona se ignora en silencio: nunca se abre un cuadro modal
por una notificacion.

La funcion ``notify`` no bloquea: el trabajo se hace en un hilo daemon.
"""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
import threading
from xml.sax.saxutils import escape


def notify(title: str, message: str) -> None:
    """Muestra una notificacion sin bloquear el hilo que la invoca."""
    title = str(title or "MusicaDL")
    message = str(message or "")
    threading.Thread(
        target=_notify_worker, args=(title, message), daemon=True
    ).start()


def _notify_worker(title: str, message: str) -> None:
    if os.name != "nt":
        return
    if _try_win10toast(title, message):
        return
    _try_powershell_toast(title, message)


def _try_win10toast(title: str, message: str) -> bool:
    try:
        from win10toast import ToastNotifier  # type: ignore
    except Exception:
        return False
    try:
        ToastNotifier().show_toast(title, message, duration=5, threaded=True)
        return True
    except Exception:
        return False


def _try_powershell_toast(title: str, message: str) -> bool:
    if os.name != "nt" or not shutil.which("powershell"):
        return False

    # Aqui-string de PowerShell con comillas simples: no interpola $ ni comillas.
    script = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, "
        "ContentType = WindowsRuntime] | Out-Null\n"
        "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, "
        "ContentType = WindowsRuntime] | Out-Null\n"
        "$xml = New-Object Windows.Data.Xml.Dom.XmlDocument\n"
        "$xml.LoadXml(@'\n"
        f"<toast><visual><binding template=\"ToastGeneric\">"
        f"<text>{escape(title)}</text><text>{escape(message)}</text>"
        "</binding></visual></toast>\n"
        "'@)\n"
        "$toast = New-Object Windows.UI.Notifications.ToastNotification $xml\n"
        "$appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\"
        "WindowsPowerShell\\v1.0\\powershell.exe'\n"
        "[Windows.UI.Notifications.ToastNotificationManager]::"
        "CreateToastNotifier($appId).Show($toast)\n"
    )
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        encoded = base64.b64encode(
            script.encode("utf-16-le")
        ).decode("ascii")
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-EncodedCommand",
                encoded,
            ],
            capture_output=True,
            timeout=20,
            creationflags=creationflags,
        )
        return proc.returncode == 0
    except Exception:
        return False
