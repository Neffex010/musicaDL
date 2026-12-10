"""Rutas portables: todo vive junto al ejecutable."""
from __future__ import annotations

import sys
from pathlib import Path


def base_dir() -> Path:
    """Carpeta donde esta el ejecutable (o el script en desarrollo)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent.parent


def data_dir() -> Path:
    p = base_dir() / "data"
    p.mkdir(parents=True, exist_ok=True)
    return p


def engines_dir() -> Path:
    p = base_dir() / "engines"
    p.mkdir(parents=True, exist_ok=True)
    return p


def cache_dir() -> Path:
    p = base_dir() / "cache"
    p.mkdir(parents=True, exist_ok=True)
    return p


def logs_dir() -> Path:
    p = base_dir() / "logs"
    p.mkdir(parents=True, exist_ok=True)
    return p
