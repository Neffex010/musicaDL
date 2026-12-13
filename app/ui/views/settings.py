"""Vista de ajustes generales + gestion de motores."""
from __future__ import annotations

import threading
from datetime import datetime, timezone
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from app.ui.theme import (
    COLORS, FONT, FONT_BOLD, FONT_SMALL, FONT_SECTION, FONT_HEADER,
    FONT_SUBTITLE,
)
from app.ui.widgets.dialogs import show_error, show_info
from app.utils import protocol


class SettingsView(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, fg_color=COLORS["bg"])
        self.app = app
        self._build()

    def _build(self):
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, 16))
        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.pack(side="left")
        ctk.CTkLabel(title_box, text="Ajustes",
                     font=FONT_HEADER,
                     text_color=COLORS["text"]).pack(anchor="w")
        ctk.CTkLabel(title_box,
                     text="Ajusta la app a tu forma de escuchar.",
                     font=FONT_SUBTITLE,
                     text_color=COLORS["text_dim"]).pack(anchor="w", pady=(2, 0))

        scroll = ctk.CTkScrollableFrame(self, fg_color=COLORS["bg"])
        scroll.pack(fill="both", expand=True)
        self.scroll = scroll

        cfg = self.app.config_store.get()

        self._section("General")
        workers = [str(i) for i in range(1, 9)]
        current_workers = str(cfg.max_workers) if str(cfg.max_workers) in workers else "2"
        self._option_row("Descargas en paralelo:", workers, current_workers,
                         lambda v: self._set_workers(int(v)))
        retry_choices = [str(i) for i in range(0, 6)]
        retry_value = str(cfg.retry_attempts)
        if retry_value not in retry_choices:
            retry_choices.append(retry_value)
        self._check_row("Reintentar fallos automáticamente:", cfg.auto_retry,
                        self._set_auto_retry)
        self._option_row("Reintentos:", retry_choices, retry_value,
                         lambda v: self._set_retry_attempts(int(v)))
        delay_choices = ["5", "10", "15", "30", "60", "120"]
        delay_value = str(cfg.retry_delay)
        if delay_value not in delay_choices:
            delay_choices.append(delay_value)
        self._option_row("Espera entre reintentos:", delay_choices, delay_value,
                         lambda v: self._set_retry_delay(int(v)))
        speed_choices = ["Sin limite", "128", "256", "512", "1024",
                         "2048", "4096"]
        speed_value = (str(cfg.speed_limit_kbps)
                       if cfg.speed_limit_kbps > 0 else "Sin limite")
        if speed_value not in speed_choices:
            speed_choices.append(speed_value)
        self._option_row("Límite de velocidad (KB/s):", speed_choices,
                         speed_value, self._set_speed_limit)
        self._check_row("Abrir carpeta al terminar:", cfg.open_folder_on_finish,
                        lambda v: self.app.config_store.update(open_folder_on_finish=v))
        self._check_row("Notificar al terminar:", cfg.notify_on_finish,
                        lambda v: self.app.config_store.update(notify_on_finish=v))
        self._path_row("Carpeta por defecto:",
                       cfg.default_output_dir or str(Path.home() / "Music" / "MusicaDL"),
                       self._set_output)

        self._section("Actualizaciones")
        self._option_row("Canal:", ["stable", "beta"], cfg.channel, self._set_channel)
        self._check_row("Comprobar al iniciar:", cfg.check_updates_on_start,
                        lambda v: self.app.config_store.update(check_updates_on_start=v))
        self._check_row("Auto-actualizar motores (cada 24 h):", cfg.auto_update_engines,
                        lambda v: self.app.config_store.update(auto_update_engines=v))
        self.manifest_entry = self._entry_row(
            "URL del manifiesto:", cfg.manifest_url, self._set_manifest,
            placeholder="Vacío = manifiesto oficial",
        )

        self.engine_status = ctk.CTkLabel(self._row_parent, text="",
                                          font=FONT_SMALL,
                                          text_color=COLORS["text_dim"],
                                          wraplength=680, justify="left")
        self.engine_status.pack(anchor="w", padx=16, pady=(6, 8))

        btns = ctk.CTkFrame(self._row_parent, fg_color="transparent")
        btns.pack(fill="x", padx=16, pady=(0, 14))
        ctk.CTkButton(btns, text="Comprobar actualización de la app",
                      width=280, height=40,
                      fg_color=COLORS["surface2"], hover_color=COLORS["border"],
                      font=FONT, command=self._check_app).pack(side="left", padx=(0, 8))
        ctk.CTkButton(btns, text="Actualizar motores ahora",
                      width=240, height=40,
                      fg_color=COLORS["primary"], hover_color=COLORS["primary_h"],
                      text_color=COLORS["on_primary"],
                      font=FONT_BOLD, command=self._update_engines).pack(side="left")

        self._build_protocol_section()

        self._section("Red")
        self._check_row("Usar proxy:", cfg.use_proxy,
                        lambda v: self.app.config_store.update(use_proxy=v))
        self._entry_row("URL del proxy:", cfg.proxy_url,
                        lambda v: self.app.config_store.update(proxy_url=v),
                        placeholder="http://user:pass@host:port")

        self._section("Acerca de")
        from app import __version__, __channel__
        ctk.CTkLabel(self._row_parent, text=f"MusicaDL v{__version__} ({__channel__})",
                     font=FONT, text_color=COLORS["text"]).pack(anchor="w", padx=16, pady=4)
        ctk.CTkLabel(self._row_parent, text="Motor: yt-dlp + ffmpeg",
                     font=FONT_SMALL, text_color=COLORS["text_dim"]).pack(anchor="w", padx=16, pady=(0, 12))
        self._refresh_versions()

    # ----------------------------------------------------------- protocolo
    def _build_protocol_section(self):
        self._section("Protocolo musicaDL://")
        row = self._row()
        ctk.CTkLabel(row, text="Abrir enlaces musicaDL:// desde el navegador:",
                     font=FONT, text_color=COLORS["text"]).pack(side="left")

        actions = ctk.CTkFrame(row, fg_color="transparent")
        actions.pack(side="right")
        self.btn_protocol = ctk.CTkButton(
            actions, text="Registrar", width=110, height=34,
            fg_color=COLORS["primary"], hover_color=COLORS["primary_h"],
            text_color=COLORS["on_primary"], font=FONT_BOLD,
            command=self._register_protocol,
        )
        self.btn_protocol.pack(side="left", padx=(0, 6))
        self.btn_unprotocol = ctk.CTkButton(
            actions, text="Quitar", width=90, height=34,
            fg_color=COLORS["surface2"], hover_color=COLORS["border"],
            font=FONT, command=self._unregister_protocol,
        )
        self.btn_unprotocol.pack(side="left")

        self.protocol_status = ctk.CTkLabel(
            self._row_parent, text="", font=FONT_SMALL,
            text_color=COLORS["text_dim"], wraplength=720, justify="left",
        )
        self.protocol_status.pack(anchor="w", padx=16, pady=(0, 12))
        self._refresh_protocol()

    def _refresh_protocol(self):
        if not protocol.available():
            text = "Solo disponible en Windows."
            state = "disabled"
        elif protocol.is_registered():
            text = f"Registrado.\n{protocol.current_command()}"
            state = "normal"
        else:
            text = ("No registrado. Registra el protocolo para abrir enlaces "
                    "desde el navegador.")
            state = "normal"
        try:
            self.protocol_status.configure(text=text)
            self.btn_protocol.configure(state=state)
            self.btn_unprotocol.configure(state=state)
        except Exception:
            pass

    def _register_protocol(self):
        try:
            protocol.register()
        except Exception as e:
            show_error(self, "No se pudo registrar",
                       f"Windows rechazó el registro del protocolo:\n{e}")
            return
        self._refresh_protocol()
        show_info(self, "Protocolo registrado",
                  "Los enlaces musicaDL:// abrirán MusicaDL.")

    def _unregister_protocol(self):
        try:
            removed = protocol.unregister()
        except Exception as e:
            show_error(self, "No se pudo quitar",
                       f"Windows rechazó la operación:\n{e}")
            return
        self._refresh_protocol()
        if removed:
            show_info(self, "Protocolo eliminado",
                      "MusicaDL ya no abrirá enlaces musicaDL://.")
        else:
            show_info(self, "Sin cambios",
                      "El protocolo no estaba registrado.")

    # ------------------------------------------------------------ bloques
    def _section(self, title: str):
        card = ctk.CTkFrame(
            self.scroll, fg_color=COLORS["surface"], corner_radius=14,
            border_width=1, border_color=COLORS["border_soft"],
        )
        card.pack(fill="x", padx=2, pady=(0, 12))
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=16, pady=(12, 8))
        ctk.CTkFrame(head, width=3, height=16, fg_color=COLORS["primary"],
                     corner_radius=2).pack(side="left", padx=(0, 8))
        ctk.CTkLabel(head, text=title, font=FONT_SECTION,
                     text_color=COLORS["primary"]).pack(side="left")
        ctk.CTkFrame(card, height=1,
                     fg_color=COLORS["border_soft"]).pack(fill="x", padx=16)
        self._row_parent = card

    def _row(self) -> ctk.CTkFrame:
        parent = getattr(self, "_row_parent", self.scroll)
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=16, pady=7)
        return row

    def _check_row(self, label: str, value: bool, cb):
        row = self._row()
        ctk.CTkLabel(row, text=label, font=FONT,
                     text_color=COLORS["text"]).pack(side="left")
        var = ctk.BooleanVar(value=value)
        ctk.CTkCheckBox(row, text="", variable=var, width=26,
                        checkbox_width=26, checkbox_height=26,
                        command=lambda: cb(var.get())).pack(side="right")

    def _option_row(self, label: str, values: list[str], current: str, cb):
        row = self._row()
        ctk.CTkLabel(row, text=label, font=FONT,
                     text_color=COLORS["text"]).pack(side="left")
        menu = ctk.CTkOptionMenu(row, values=values, width=150, height=34,
                                 font=FONT, command=cb)
        menu.set(current)
        menu.pack(side="right")

    def _entry_row(self, label: str, value: str, cb, placeholder: str = ""):
        row = self._row()
        ctk.CTkLabel(row, text=label, font=FONT,
                     text_color=COLORS["text"]).pack(side="left")
        e = ctk.CTkEntry(row, width=340, height=34, font=FONT,
                         placeholder_text=placeholder)
        if value:
            e.insert(0, value)
        e.bind("<FocusOut>", lambda ev: cb(e.get()))
        e.bind("<Return>", lambda ev: cb(e.get()))
        e.pack(side="right")
        return e

    def _path_row(self, label: str, value: str, cb):
        row = self._row()
        ctk.CTkLabel(row, text=label, font=FONT,
                     text_color=COLORS["text"]).pack(side="left")
        frame = ctk.CTkFrame(row, fg_color="transparent")
        frame.pack(side="right")
        e = ctk.CTkEntry(frame, width=300, height=34, font=FONT)
        e.insert(0, value)
        e.pack(side="left")
        e.bind("<FocusOut>", lambda ev: cb(e.get()))
        ctk.CTkButton(frame, text="...", width=40, height=34,
                      fg_color=COLORS["surface2"], hover_color=COLORS["border"],
                      command=lambda: self._browse(e, cb)).pack(side="left", padx=4)

    def _browse(self, entry, cb):
        d = filedialog.askdirectory(initialdir=entry.get() or str(Path.home()),
                                    parent=self.winfo_toplevel())
        if d:
            entry.delete(0, "end")
            entry.insert(0, d)
            cb(d)

    # ------------------------------------------------------------ acciones
    def _refresh_versions(self):
        v = self.app.engine.get_versions()
        self.engine_status.configure(
            text=f"yt-dlp: {v.get('yt-dlp', '?')}   |   ffmpeg: {v.get('ffmpeg', '?')}")

    def _set_workers(self, v: int):
        self.app.config_store.update(max_workers=v)
        self.app.queue.set_max_workers(v)

    def _set_auto_retry(self, v: bool):
        self.app.config_store.update(auto_retry=v)
        self.app.queue.auto_retry = v

    def _set_retry_attempts(self, v: int):
        self.app.config_store.update(retry_attempts=v)
        self.app.queue.retry_attempts = max(0, min(10, v))

    def _set_retry_delay(self, v: int):
        self.app.config_store.update(retry_delay=v)
        self.app.queue.retry_delay = max(1, min(600, v))

    def _set_speed_limit(self, label: str):
        try:
            kbps = int(label)
        except (TypeError, ValueError):
            kbps = 0
        kbps = max(0, kbps)
        self.app.config_store.update(speed_limit_kbps=kbps)
        self.app.engine.speed_limit_kbps = kbps

    def _set_channel(self, v: str):
        self.app.config_store.update(channel=v)
        self.app.updater.channel = v

    def _set_output(self, v: str):
        self.app.config_store.update(default_output_dir=v)

    def _set_manifest(self, v: str):
        v = (v or "").strip()
        self.app.config_store.update(manifest_url=v)
        self.app.updater.set_manifest_url(v)

    def _check_app(self):
        # Guarda lo escrito aunque el campo no haya perdido el foco.
        self._set_manifest(self.manifest_entry.get())
        self.engine_status.configure(text="Buscando actualización...")

        def work():
            info = self.app.updater.check_app_update()
            error = self.app.updater.last_error

            def apply():
                if info:
                    self.engine_status.configure(
                        text=f"Nueva version disponible: {info.app_version}")
                    self.app._notify_app_update(info)
                elif error:
                    self.engine_status.configure(text=f"Error: {error}")
                    show_error(self, "No se pudo comprobar",
                               f"No se pudo consultar el manifiesto de "
                               f"actualizaciones:\n{error}")
                else:
                    self.engine_status.configure(
                        text="Estás en la última versión.")

            self.after(0, apply)

        threading.Thread(target=work, daemon=True).start()

    def _update_engines(self):
        self.engine_status.configure(text="Actualizando motores... puede tardar unos minutos.")

        def work():
            try:
                res = self.app.updater.update_engines_if_needed()
                msg = "  |  ".join(f"{k}: {v}" for k, v in res.items())
            except Exception as e:
                msg = f"Error: {e}"

            def apply():
                self.engine_status.configure(text=msg)
                self._refresh_versions()
                self.app.config_store.update(
                    last_engine_check=datetime.now(timezone.utc).isoformat(
                        timespec="seconds")
                )

            self.after(0, apply)

        threading.Thread(target=work, daemon=True).start()
