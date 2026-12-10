"""bootstrap.py — Descarga los motores la primera vez."""
from app.utils.paths import engines_dir
from app.updater import Updater

engines_dir().mkdir(parents=True, exist_ok=True)
u = Updater("0.0.0")
print("Descargando yt-dlp...")
print("  version:", u.update_ytdlp())
print("Descargando ffmpeg...")
print("  version:", u.update_ffmpeg())
print("Listo.")
