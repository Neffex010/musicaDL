"""Genera un release portable de MusicaDL y su manifiesto de actualizacion.

Ejemplos::

    # Compila, sube la version a 2.2.0 y genera dist + releases/latest.json
    .venv\\Scripts\\python.exe release.py --version 2.2.0 --changelog "Arreglos"

    # Empaqueta un build ya existente (sin recompilar)
    .venv\\Scripts\\python.exe release.py --no-build --version 2.2.0

    # Indica la URL publica del ZIP para que el auto-update funcione
    .venv\\Scripts\\python.exe release.py --version 2.2.0 ^
        --url https://github.com/usuario/musicaDL/releases/download/v2.2.0/MusicaDL-2.2.0.zip

El ZIP contiene el contenido de ``dist/MusicaDL`` en la raiz (sin carpeta
contenedora) porque ``launcher.py`` lo descomprime directamente sobre la app.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
APP_INIT = BASE / "app" / "__init__.py"
DEFAULT_DIST = BASE / "dist" / "MusicaDL"
DEFAULT_OUT = BASE / "releases"

VERSION_RE = re.compile(r'(__version__\s*=\s*")([^"]+)(")')
CHANNEL_RE = re.compile(r'(__channel__\s*=\s*")([^"]+)(")')
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")

SKIP_PARTS = {"__pycache__", "data", "cache", "logs", "update_staging"}
SKIP_SUFFIXES = (".bak", ".tmp", ".pyc", ".pyo")


def read_current() -> tuple[str, str]:
    text = APP_INIT.read_text(encoding="utf-8")
    version = VERSION_RE.search(text)
    channel = CHANNEL_RE.search(text)
    if not version or not channel:
        raise SystemExit("No se pudo leer __version__/__channel__ en app/__init__.py")
    return version.group(2), channel.group(2)


def bump_source(version: str, channel: str, quiet: bool = False) -> None:
    text = APP_INIT.read_text(encoding="utf-8")
    text = VERSION_RE.sub(rf'\g<1>{version}\g<3>', text)
    text = CHANNEL_RE.sub(rf'\g<1>{channel}\g<3>', text)
    APP_INIT.write_text(text, encoding="utf-8")
    if not quiet:
        print(f"Version actualizada en app/__init__.py: {version} ({channel})")


def require_pyinstaller() -> None:
    import importlib.util

    if importlib.util.find_spec("PyInstaller") is None:
        raise SystemExit(
            "PyInstaller no esta instalado en este entorno.\n"
            "Instalalo con: .venv\\Scripts\\pip install pyinstaller"
        )


def build() -> None:
    print("Compilando con PyInstaller...")
    cmd = [sys.executable, "-m", "PyInstaller", "build.spec",
           "--clean", "--noconfirm"]
    try:
        subprocess.run(cmd, cwd=BASE, check=True)
    except FileNotFoundError:
        raise SystemExit("PyInstaller no esta instalado en este entorno.")
    except subprocess.CalledProcessError as e:
        raise SystemExit(f"PyInstaller fallo con codigo {e.returncode}.")


def add_tree(zf: zipfile.ZipFile, root: Path, prefix: str = "") -> None:
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if any(part in SKIP_PARTS for part in rel.parts):
            continue
        if rel.as_posix().lower().endswith(SKIP_SUFFIXES):
            continue
        zf.write(path, prefix + rel.as_posix())


def make_zip(dist: Path, target: Path, engines: Path | None) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED,
                         compresslevel=9) as zf:
        add_tree(zf, dist)
        if engines is not None and engines.is_dir():
            add_tree(zf, engines, prefix="engines/")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def engine_version(name: str) -> str:
    path = BASE / "engines" / f"{name}.version"
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def main() -> int:
    current_version, current_channel = read_current()

    parser = argparse.ArgumentParser(
        description="Empaqueta MusicaDL y genera releases/latest.json."
    )
    parser.add_argument("--version", default=current_version,
                        help=f"Version del release (actual: {current_version})")
    parser.add_argument("--channel", default=current_channel,
                        choices=["stable", "beta"],
                        help=f"Canal del release (actual: {current_channel})")
    parser.add_argument("--changelog", default="",
                        help="Notas de version visibles en el dialogo.")
    parser.add_argument("--changelog-file", type=Path,
                        help="Archivo de texto con las notas de version.")
    parser.add_argument("--url", default="",
                        help="URL publica del ZIP (la que usara el auto-update).")
    parser.add_argument("--base-url", default="",
                        help="URL base; se le anade el nombre del ZIP.")
    parser.add_argument("--no-build", action="store_true",
                        help="No compila; empaqueta el dist existente.")
    parser.add_argument("--no-engines", action="store_true",
                        help="No incluye engines/ en el ZIP.")
    parser.add_argument("--dist", type=Path, default=DEFAULT_DIST)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    if not SEMVER_RE.match(args.version):
        raise SystemExit("La version debe tener el formato X.Y.Z")

    changelog = args.changelog.strip()
    if args.changelog_file:
        changelog = args.changelog_file.read_text(encoding="utf-8").strip()

    if not args.no_build:
        require_pyinstaller()
        old_version, old_channel = current_version, current_channel
        bump_source(args.version, args.channel)
        try:
            build()
        except BaseException:
            # No dejes la version subida si el build no llego a generarse.
            bump_source(old_version, old_channel, quiet=True)
            raise
    elif args.version != current_version:
        print(f"Aviso: --no-build no modifica app/__init__.py "
              f"(sigue en {current_version}).")

    if not args.dist.is_dir():
        raise SystemExit(f"No existe el build: {args.dist}")

    filename = f"MusicaDL-{args.version}.zip"
    zip_path = args.out / filename
    engines = None if args.no_engines else BASE / "engines"
    make_zip(args.dist, zip_path, engines)

    digest = sha256(zip_path)
    size_mb = zip_path.stat().st_size / (1024 * 1024)

    url = args.url.strip()
    if not url and args.base_url:
        url = args.base_url.rstrip("/") + "/" + filename

    manifest = {
        "version": args.version,
        "channel": args.channel,
        "published_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "changelog": changelog,
        "downloads": {
            "windows-x64": {"url": url, "sha256": digest},
        },
        "engines": {
            "yt-dlp": {"version": engine_version("yt-dlp"),
                       "url": "", "sha256": ""},
            "ffmpeg": {"version": engine_version("ffmpeg"),
                       "url": "", "sha256": ""},
        },
    }

    from app.utils.io import write_text_atomic
    manifest_path = args.out / "latest.json"
    write_text_atomic(
        manifest_path,
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
    )

    print()
    print(f"ZIP:      {zip_path}  ({size_mb:.1f} MB)")
    print(f"SHA256:   {digest}")
    print(f"Manifest: {manifest_path}")
    print(f"Version:  {args.version} ({args.channel})")
    if url:
        print(f"URL:      {url}")
    else:
        print("Aviso: el manifiesto no tiene URL de descarga.")
        print("Sube el ZIP y vuelve a ejecutar con --url o --base-url.")
    print()
    print("Siguiente paso: sube el ZIP y publica releases/latest.json.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
