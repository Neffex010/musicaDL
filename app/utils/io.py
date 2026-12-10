"""Escritura segura de archivos de configuracion.

Escribe a un archivo temporal y reemplaza el original de forma atomica.
Antes de reemplazar guarda una copia ``.bak`` para poder recuperarse de una
escritura interrumpida o de un JSON corrupto.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path


def write_text_atomic(path: Path, text: str) -> None:
    """Escribe ``text`` en ``path`` sin dejar el archivo a medias."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        if path.exists():
            try:
                shutil.copy2(path, path.with_suffix(path.suffix + ".bak"))
            except OSError:
                pass
        os.replace(tmp, path)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def read_text_with_backup(path: Path) -> str:
    """Lee ``path`` o su ``.bak``; lanza FileNotFoundError si no hay ninguno."""
    for candidate in (path, path.with_suffix(path.suffix + ".bak")):
        if candidate.exists():
            try:
                return candidate.read_text(encoding="utf-8")
            except OSError:
                continue
    raise FileNotFoundError(path)
