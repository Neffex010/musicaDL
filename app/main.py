"""Punto de entrada de la app."""

from __future__ import annotations

import sys
import os
from urllib.parse import parse_qs, unquote, urlparse

# Asegurar que las DLL de ffmpeg se encuentren en el PATH
from app.utils.paths import engines_dir

PROTOCOL = "musicadl://"


def _extract_url(arg: str) -> str:
    """Extrae la URL de un argumento ``musicaDL://...``.

    Formatos aceptados::

        musicaDL://https://www.youtube.com/watch?v=...
        musicaDL://open?url=https%3A%2F%2F...
        musicaDL://www.youtube.com/watch?v=...
    """
    if not arg:
        return ""
    raw = arg.strip().strip('"').strip("'")
    if not raw.lower().startswith(PROTOCOL):
        return ""

    rest = raw[len(PROTOCOL):].strip().lstrip("/")
    if not rest:
        return ""

    # Caso habitual: la URL va tal cual tras el protocolo (a veces codificada).
    decoded = unquote(rest)
    if decoded.lower().startswith(("http://", "https://")):
        return decoded

    parsed = urlparse(PROTOCOL + rest)

    # Formato "open?url=..." (o cualquier query con url/u/q).
    query = parse_qs(parsed.query)
    for key in ("url", "u", "q"):
        values = query.get(key)
        if values and values[0].strip():
            return values[0].strip()

    # Formato "open/https://..." o "musicaDL://dominio/ruta".
    path = parsed.path.lstrip("/")
    decoded_path = unquote(path)
    if decoded_path.lower().startswith(("http://", "https://")):
        return decoded_path

    if parsed.netloc:
        host = parsed.netloc
        if "." in host or host.lower() == "localhost" or ":" in host:
            url = f"https://{host}{parsed.path}"
            if parsed.query:
                url += "?" + parsed.query
            if parsed.fragment:
                url += "#" + parsed.fragment
            return url

    return ""


def _setup_path():
    e = engines_dir()
    if e.exists():
        os.environ["PATH"] = str(e) + os.pathsep + os.environ.get("PATH", "")


def _install_exception_hooks(app=None):
    """Registra los errores no controlados en el log y avisa al usuario.

    En el EXE no hay consola, asi que sin esto un fallo de Tk o de un hilo
    desaparece sin dejar rastro.
    """
    import threading
    import time
    import traceback

    from app.utils.log import log

    last_shown = [0.0]

    def can_show() -> bool:
        now = time.monotonic()
        if now - last_shown[0] < 5.0:
            return False
        last_shown[0] = now
        return True

    def report(kind: str, exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        log.error("%s:\n%s", kind, text)
        if app is None or not can_show():
            return
        try:
            from app.ui.widgets.dialogs import show_details
            show_details(app, "Error inesperado", text)
        except Exception:
            pass

    def sys_hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        report("Excepcion no controlada", exc_type, exc, tb)

    def thread_hook(args):
        if args.exc_type is SystemExit:
            return
        report("Excepcion en segundo plano", args.exc_type,
               args.exc_value, args.exc_traceback)

    sys.excepthook = sys_hook
    threading.excepthook = thread_hook

    if app is not None:
        app.report_callback_exception = lambda exc, val, tb: report(
            "Excepcion en la interfaz", exc, val, tb
        )


def run():
    _setup_path()
    _install_exception_hooks()

    urls: list[str] = []
    for arg in sys.argv[1:]:
        try:
            url = _extract_url(arg)
        except Exception:
            continue
        if url and url not in urls:
            urls.append(url)

    from app.utils.single_instance import SingleInstance

    instance = SingleInstance()
    if not instance.acquire():
        # Ya hay una ventana abierta: reenviamos las URLs y salimos.
        for _ in range(3):
            if instance.send_to_existing(urls, focus=True):
                return
            import time
            time.sleep(0.3)
        return

    from app.ui.main_window import MainWindow

    app = MainWindow(initial_urls=urls)
    _install_exception_hooks(app)

    def _on_external(received: list[str], focus: bool):
        try:
            app.after(0, lambda: app.handle_external(received, focus))
        except Exception:
            pass

    instance.start(_on_external)
    try:
        app.mainloop()
    finally:
        instance.close()


if __name__ == "__main__":
    run()
