"""Registro del protocolo ``musicaDL://`` en Windows (HKEY_CURRENT_USER)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

from app.utils.paths import base_dir

PROTOCOL = "musicaDL"
REG_PATH = rf"Software\Classes\{PROTOCOL}"


def available() -> bool:
    return os.name == "nt"


def python_executable() -> Path:
    """Python a usar cuando la app corre desde el codigo fuente."""
    venv = base_dir() / ".venv" / "Scripts" / "python.exe"
    if venv.exists():
        return venv
    return Path(sys.executable)


def command() -> str:
    """Comando que Windows ejecutara al abrir un enlace ``musicaDL://``."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" "%1"'
    launcher = base_dir() / "launcher.py"
    return f'"{python_executable()}" "{launcher}" "%1"'


def icon_path() -> str:
    icon = base_dir() / "assets" / "icon.ico"
    if icon.exists():
        return f"{icon},0"
    exe = Path(sys.executable)
    return str(exe)


def _refresh_shell() -> None:
    try:
        import ctypes

        SHCNE_ASSOCCHANGED = 0x08000000
        SHCNF_IDLIST = 0x0000
        ctypes.windll.shell32.SHChangeNotify(
            SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None
        )
    except Exception:
        pass


def is_registered() -> bool:
    if not available():
        return False
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, rf"{REG_PATH}\shell\open\command"
        ):
            return True
    except OSError:
        return False


def current_command() -> str:
    if not available():
        return ""
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, rf"{REG_PATH}\shell\open\command"
        ) as key:
            value, _ = winreg.QueryValueEx(key, "")
            return str(value or "")
    except OSError:
        return ""


def register() -> None:
    """Registra el protocolo. Lanza una excepcion legible si falla."""
    if not available():
        raise RuntimeError("El protocolo solo esta disponible en Windows.")
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_PATH) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "URL:MusicaDL Protocol")
        winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")
        winreg.SetValueEx(key, "FriendlyTypeName", 0, winreg.REG_SZ, "MusicaDL")

    with winreg.CreateKey(
        winreg.HKEY_CURRENT_USER, rf"{REG_PATH}\DefaultIcon"
    ) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, icon_path())

    with winreg.CreateKey(
        winreg.HKEY_CURRENT_USER, rf"{REG_PATH}\shell\open\command"
    ) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, command())

    _refresh_shell()


def _delete_tree(path: str) -> bool:
    import winreg

    subkeys: list[str] = []
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_READ) as key:
            index = 0
            while True:
                try:
                    subkeys.append(winreg.EnumKey(key, index))
                except OSError:
                    break
                index += 1
    except FileNotFoundError:
        return False

    for subkey in subkeys:
        _delete_tree(path + "\\" + subkey)

    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)
    except FileNotFoundError:
        return False
    return True


def unregister() -> bool:
    if not available():
        raise RuntimeError("El protocolo solo esta disponible en Windows.")
    removed = _delete_tree(REG_PATH)
    if removed:
        _refresh_shell()
    return removed
