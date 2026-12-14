"""Ventana principal con sidebar y sistema de vistas."""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import customtkinter as ctk

from app import __version__, __channel__
from app.config import ConfigStore
from app.core.engine import Engine
from app.core.profiles import ProfileStore
from app.core.queue import DownloadQueue, Status
from app.ui.theme import (
    COLORS, FONT, FONT_TITLE, FONT_SMALL, THEME_PATH,
    FONT_NAV, FONT_NAV_ACTIVE, FONT_SUBTITLE, FONT_BADGE,
)
from app.ui.views.downloads import DownloadsView
from app.ui.views.library import LibraryView
from app.ui.views.profiles import ProfilesView
from app.ui.views.settings import SettingsView
from app.updater import Updater
from app.utils.paths import resource_path

ENGINE_CHECK_INTERVAL = timedelta(hours=24)


class MainWindow(ctk.CTk):
    def __init__(self, initial_urls: list[str] | None = None):
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme(str(THEME_PATH))
        super().__init__()
        self._initial_urls = list(initial_urls or [])
        self.title("MusicaDL")
        self._fit_geometry()
        self.minsize(980, 620)

        self.configure(fg_color=COLORS["bg"])
        self._apply_icon()

        self.config_store = ConfigStore()
        self.profile_store = ProfileStore()
        self.engine = Engine()
        cfg = self.config_store.get()
        self.engine.speed_limit_kbps = cfg.speed_limit_kbps
        self.queue = DownloadQueue(
            self.engine,
            max_workers=cfg.max_workers,
            profile_store=self.profile_store,
            auto_retry=cfg.auto_retry,
            retry_attempts=cfg.retry_attempts,
            retry_delay=cfg.retry_delay,
        )
        # Respeta los ajustes en tiempo real.
        self.queue.notify_enabled = (
            lambda: self.config_store.get().notify_on_finish
        )
        self.queue.proxy_provider = self._current_proxy
        self.queue.open_folder_provider = (
            lambda: self.config_store.get().open_folder_on_finish
        )

        self.updater = Updater(
            __version__,
            self.config_store.get().channel,
            manifest_url=self.config_store.get().manifest_url,
            proxy_provider=self._current_proxy,
        )

        self._build_sidebar()
        self._build_content()
        self.show_view("downloads")
        try:
            self.queue.restore()
        except Exception:
            pass

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.queue.start()

        if self._initial_urls:
            self.after(300, self._enqueue_initial_urls)

        if self.config_store.get().check_updates_on_start:
            self.after(1500, self._check_updates_background)

        if self.config_store.get().auto_update_engines:
            self.after(2500, self._auto_update_engines)

    # ------------------------------------------------------------ utilidades
    def _fit_geometry(self):
        """Elige un tamano inicial que quepa en la pantalla del usuario."""
        try:
            scale = ctk.ScalingTracker.get_window_scaling(self) or 1.0
        except Exception:
            scale = 1.0
        try:
            screen_w = self.winfo_screenwidth() / scale
            screen_h = self.winfo_screenheight() / scale
        except Exception:
            self.geometry("1200x780")
            return
        width = min(1200, max(980, int(screen_w * 0.92)))
        height = min(780, max(620, int(screen_h * 0.80)))
        x = max(0, int((screen_w - width) / 2))
        y = max(0, int((screen_h - height) / 2) - 10)
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _current_proxy(self) -> str:
        cfg = self.config_store.get()
        return cfg.proxy_url if cfg.use_proxy else ""

    def _apply_icon(self):
        for name in ("icon.ico", "icon.png"):
            path = resource_path("assets", name)
            if not path.exists():
                continue
            try:
                if path.suffix.lower() == ".ico":
                    self.iconbitmap(str(path))
                else:
                    from tkinter import PhotoImage
                    self._icon_image = PhotoImage(file=str(path))
                    self.iconphoto(True, self._icon_image)
                return
            except Exception:
                continue

    # ----------------------------------------------------------------- UI
    def _build_sidebar(self):
        self.sidebar = ctk.CTkFrame(self, width=268, fg_color=COLORS["surface"],
                                    corner_radius=0)
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)

        logo = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        logo.pack(fill="x", padx=22, pady=(30, 18))
        ctk.CTkLabel(logo, text="MusicaDL",
                     font=FONT_TITLE, text_color=COLORS["primary"]).pack(anchor="w")
        ctk.CTkLabel(logo, text="Tu música, en orden",
                     font=FONT_SUBTITLE,
                     text_color=COLORS["text_dim"]).pack(anchor="w", pady=(2, 0))
        ctk.CTkLabel(
            logo, text=f"v{__version__}  ·  {__channel__}",
            font=FONT_BADGE, text_color=COLORS["text_dim"],
            fg_color=COLORS["surface2"], corner_radius=6,
        ).pack(anchor="w", pady=(10, 0), ipadx=8, ipady=3)

        ctk.CTkFrame(self.sidebar, height=1,
                     fg_color=COLORS["border_soft"]).pack(
            fill="x", padx=22, pady=(0, 14))

        self.nav_buttons: dict[str, ctk.CTkButton] = {}
        self.nav_bars: dict[str, ctk.CTkFrame] = {}
        items = [
            ("downloads", "Descargas"),
            ("library",   "Biblioteca"),
            ("profiles",  "Perfiles"),
            ("settings",  "Ajustes"),
        ]
        for key, label in items:
            item = ctk.CTkFrame(self.sidebar, fg_color="transparent")
            item.pack(fill="x", padx=12, pady=2)
            bar = ctk.CTkFrame(item, width=3, height=24, fg_color="transparent",
                               corner_radius=2)
            bar.pack(side="left", fill="y", padx=(0, 5), pady=9)
            btn = ctk.CTkButton(
                item, text=label, anchor="w",
                fg_color="transparent", text_color=COLORS["text_dim"],
                hover_color=COLORS["surface2"],
                command=lambda k=key: self.show_view(k),
                font=FONT_NAV, height=42, corner_radius=8,
            )
            btn.pack(side="left", fill="x", expand=True)
            self.nav_buttons[key] = btn
            self.nav_bars[key] = bar

        spacer = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        spacer.pack(fill="both", expand=True)

        engines_box = ctk.CTkFrame(self.sidebar, fg_color=COLORS["surface2"],
                                   corner_radius=10)
        engines_box.pack(fill="x", padx=14, pady=(0, 12))
        head = ctk.CTkFrame(engines_box, fg_color="transparent")
        head.pack(fill="x", padx=12, pady=(10, 2))
        self.engines_dot = ctk.CTkLabel(
            head, text="●", width=12, font=("Segoe UI", 10),
            text_color=COLORS["text_faint"],
        )
        self.engines_dot.pack(side="left", padx=(0, 6))
        ctk.CTkLabel(head, text="Motores", font=FONT_SMALL,
                     text_color=COLORS["text_dim"]).pack(side="left")
        self.engines_status = ctk.CTkLabel(
            engines_box, text="verificando...",
            font=FONT_SMALL, text_color=COLORS["text"], justify="left"
        )
        self.engines_status.pack(anchor="w", padx=12, pady=(0, 10))
        self.after(300, self._refresh_engines_status)

        ctk.CTkLabel(
            self.sidebar, text="Ctrl+F buscar  ·  Ctrl+L limpiar",
            font=("Segoe UI", 10), text_color=COLORS["text_faint"],
        ).pack(anchor="w", padx=22, pady=(0, 16))

    def _build_content(self):
        self.content = ctk.CTkFrame(self, fg_color=COLORS["bg"], corner_radius=0)
        self.content.pack(side="left", fill="both", expand=True)
        self.views: dict[str, ctk.CTkFrame] = {}

    def show_view(self, name: str):
        for v in self.views.values():
            v.pack_forget()
        if name not in self.views:
            self.views[name] = self._create_view(name)
        self.views[name].pack(fill="both", expand=True, padx=22, pady=22)
        for k, b in self.nav_buttons.items():
            selected = k == name
            b.configure(
                fg_color=COLORS["surface2"] if selected else "transparent",
                hover_color=COLORS["surface2"],
                text_color=COLORS["primary"] if selected else COLORS["text_dim"],
                font=FONT_NAV_ACTIVE if selected else FONT_NAV,
            )
            bar = self.nav_bars.get(k)
            if bar is not None:
                bar.configure(
                    fg_color=COLORS["primary"] if selected else "transparent"
                )

    def _create_view(self, name: str) -> ctk.CTkFrame:
        return {
            "downloads": lambda: DownloadsView(self.content, self),
            "library":   lambda: LibraryView(self.content, self),
            "profiles":  lambda: ProfilesView(self.content, self),
            "settings":  lambda: SettingsView(self.content, self),
        }[name]()

    def _refresh_engines_status(self):
        v = self.engine.get_versions()
        txt = f"yt-dlp: {v.get('yt-dlp', '?')}\nffmpeg: {v.get('ffmpeg', '?')}"
        try:
            ready = self.engine.is_ready()[0]
        except Exception:
            ready = False
        try:
            self.engines_status.configure(text=txt)
            self.engines_dot.configure(
                text_color=COLORS["success"] if ready else COLORS["warning"]
            )
        except Exception:
            return
        self.after(5000, self._refresh_engines_status)

    # -------------------------------------------------------------- updates
    def _check_updates_background(self):
        def worker():
            try:
                info = self.updater.check_app_update()
                if info:
                    try:
                        self.after(0, lambda: self._notify_app_update(info))
                    except Exception:
                        pass
            except Exception as e:
                print(f"[updater] {e}")
        threading.Thread(target=worker, daemon=True).start()

    def _notify_app_update(self, info):
        from app.ui.widgets.dialogs import UpdateDialog
        UpdateDialog(self, info, self.updater)

    @staticmethod
    def _recent_check(stamp: str) -> bool:
        if not stamp:
            return False
        try:
            when = datetime.fromisoformat(stamp)
        except ValueError:
            return False
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - when < ENGINE_CHECK_INTERVAL

    def _auto_update_engines(self):
        cfg = self.config_store.get()
        if not cfg.auto_update_engines:
            return
        if self._recent_check(cfg.last_engine_check):
            return

        def worker():
            try:
                result = self.updater.update_engines_if_needed()
            except Exception as e:
                print(f"[engines] {e}")
                result = {}
            try:
                self.after(0, lambda: self._after_engine_update(result))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _after_engine_update(self, result: dict[str, str]):
        self.config_store.update(
            last_engine_check=datetime.now(timezone.utc).isoformat(timespec="seconds")
        )
        try:
            self._refresh_engines_status()
        except Exception:
            pass
        changed = {k: v for k, v in result.items()
                   if v not in ("sin cambios", "sin datos")}
        if changed:
            try:
                from app.utils.notify import notify
                detail = "  |  ".join(f"{k}: {v}" for k, v in changed.items())
                notify("Motores actualizados", detail)
            except Exception:
                pass

    # ------------------------------------------------------------- URLs
    def _enqueue_initial_urls(self):
        """Anade URLs recibidas por linea de comandos o protocolo URI."""
        if not self._initial_urls:
            return
        urls = self._initial_urls[:]
        self._initial_urls.clear()
        self.enqueue_urls(urls)

    def enqueue_urls(self, urls: list[str]):
        """Punto de entrada para URLs externas (protocolo o segunda instancia)."""
        urls = [u.strip() for u in (urls or []) if u and u.strip()]
        if not urls:
            return
        try:
            self.show_view("downloads")
            view = self.views.get("downloads")
            if view is not None and hasattr(view, "add_urls"):
                view.add_urls(urls)
                self.lift()
                self.focus_force()
        except Exception:
            pass

    def handle_external(self, urls: list[str], focus: bool = True):
        """Atiende una peticion de otra instancia (URL o simple foco)."""
        if urls:
            self.enqueue_urls(urls)
        if focus:
            try:
                self.deiconify()
                self.lift()
                self.focus_force()
            except Exception:
                pass

    def refresh_profile_menus(self, preferred: str | None = None):
        """Sincroniza los desplegables de perfiles tras editarlos."""
        view = self.views.get("downloads")
        if view is not None and hasattr(view, "refresh_profiles"):
            try:
                view.refresh_profiles(preferred)
            except Exception:
                pass

    # --------------------------------------------------------------- cierre
    def _has_active_tasks(self) -> bool:
        active = (Status.QUEUED, Status.DOWNLOADING, Status.PROCESSING,
                  Status.RETRYING)
        return any(t.status in active for t in self.queue.tasks.values())

    def _profiles_dirty(self) -> bool:
        view = self.views.get("profiles")
        if view is None:
            return False
        checker = getattr(view, "is_dirty", None)
        try:
            return bool(checker()) if callable(checker) else False
        except Exception:
            return False

    def _confirm_close(self) -> bool:
        active = self._has_active_tasks()
        dirty = self._profiles_dirty()
        if not active and not dirty:
            return True

        parts = []
        if active:
            parts.append(
                "Hay descargas activas o en cola. Se detendran y se reanudaran "
                "la proxima vez que abras MusicaDL."
            )
        if dirty:
            parts.append("Hay cambios sin guardar en Perfiles.")
        parts.append("Seguro que quieres cerrar?")
        from app.ui.widgets.dialogs import ask_confirm
        return ask_confirm(self, "Cerrar MusicaDL", "\n\n".join(parts),
                           ok_text="Cerrar")

    def _on_close(self):
        if not self._confirm_close():
            return
        try:
            self.queue.stop()
        except Exception:
            pass
        self.config_store.save()
        self.destroy()
