"""Launcher: aplica auto-actualizaciones pendientes y luego lanza la app."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from app.utils.paths import base_dir, data_dir

BASE = base_dir()
PENDING = data_dir() / "pending_update.json"
STAGING = BASE / "update_staging"


def apply_pending_update() -> bool:
    """Si hay un ZIP pendiente, lo descomprime sobre la app y reinicia."""
    if not PENDING.exists():
        return False
    try:
        info = json.loads(PENDING.read_text(encoding="utf-8"))
        zip_path = Path(info["zip"])
        if not zip_path.is_absolute():
            zip_path = BASE / zip_path
        if not zip_path.exists():
            PENDING.unlink(missing_ok=True)
            return False

        if STAGING.exists():
            shutil.rmtree(STAGING)
        with zipfile.ZipFile(zip_path) as zf:
            for member in zf.namelist():
                target = (STAGING / member).resolve()
                if not str(target).startswith(str(STAGING.resolve())):
                    raise RuntimeError("El ZIP contiene rutas no seguras")
            zf.extractall(STAGING)

        # Reemplazar archivos (preservando engines/, data/, cache/ y logs/).
        protected = {"engines", "data", "cache", "logs"}
        for src in STAGING.rglob("*"):
            if src.is_file():
                rel = src.relative_to(STAGING)
                if rel.parts and rel.parts[0] in protected:
                    continue
                dst = BASE / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.move(str(src), str(dst))
                except PermissionError:
                    pass  # archivo en uso, se actualizara en el proximo reinicio

        shutil.rmtree(STAGING, ignore_errors=True)
        try:
            zip_path.unlink()
        except OSError:
            pass
        PENDING.unlink(missing_ok=True)
        return True
    except Exception as e:
        print(f"[launcher] error aplicando actualizacion: {e}")
        return False


def restart():
    """Reinicia el proceso con los mismos argumentos."""
    if getattr(sys, "frozen", False):
        argv = [sys.executable] + sys.argv[1:]
    else:
        argv = [sys.executable, str(Path(sys.argv[0]).resolve())] + sys.argv[1:]
    subprocess.Popen(argv)
    sys.exit(0)


def main():
    if apply_pending_update():
        print("[launcher] actualizacion aplicada, reiniciando...")
        restart()

    # Lanzar la app
    from app.main import run

    run()


if __name__ == "__main__":
    main()
