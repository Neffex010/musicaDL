"""Dialogos reutilizables, con el mismo tema calido de la app."""
from __future__ import annotations

import threading
from typing import Callable

import customtkinter as ctk

from app.ui.theme import (
    COLORS, FONT, FONT_BOLD, FONT_SMALL, FONT_SECTION,
)


class _Dialog(ctk.CTkToplevel):
    """Base modal: se centra sobre la ventana padre y bloquea la interaccion."""

    def __init__(self, parent, title: str, width: int = 460, height: int = 220):
        window = parent.winfo_toplevel() if hasattr(parent, "winfo_toplevel") else parent
        super().__init__(window)
        self._parent = window
        self.result = None
        self.title(title)
        self.geometry(f"{width}x{height}")
        self.resizable(False, False)
        self.configure(fg_color=COLORS["bg"])
        try:
            self.transient(window)
            self.update_idletasks()
            self._center(window, width, height)
            self.after(30, self._grab)
        except Exception:
            pass
        self.bind("<Escape>", lambda _e: self._cancel())

    def _grab(self):
        try:
            self.grab_set()
            self.lift()
            self.focus_force()
        except Exception:
            pass

    def _center(self, parent, width: int, height: int):
        try:
            px = parent.winfo_rootx()
            py = parent.winfo_rooty()
            pw = parent.winfo_width()
            ph = parent.winfo_height()
            x = px + max(0, (pw - width) // 2)
            y = py + max(0, (ph - height) // 3)
            self.geometry(f"{width}x{height}+{x}+{y}")
        except Exception:
            pass

    def _cancel(self):
        self.result = None
        self.destroy()

    def _close_with(self, value):
        self.result = value
        self.destroy()


def _message(parent, title: str, message: str, danger: bool = False,
             confirm: bool = False, ok_text: str = "Aceptar",
             cancel_text: str = "Cancelar") -> bool:
    height = 250 if confirm else 220
    dialog = _Dialog(parent, title, 480, height)

    accent = COLORS["danger"] if danger else COLORS["primary"]

    ctk.CTkLabel(
        dialog, text=title, font=FONT_SECTION, text_color=accent,
        anchor="w",
    ).pack(fill="x", padx=24, pady=(24, 8))

    ctk.CTkLabel(
        dialog, text=message, font=FONT, text_color=COLORS["text"],
        justify="left", wraplength=420, anchor="w",
    ).pack(fill="x", padx=24)

    btns = ctk.CTkFrame(dialog, fg_color="transparent")
    btns.pack(fill="x", padx=24, pady=(20, 20), side="bottom")

    def accept():
        dialog._close_with(True)

    ctk.CTkButton(
        btns, text=ok_text, width=140, height=40,
        fg_color=COLORS["danger"] if danger else COLORS["primary"],
        hover_color=COLORS["danger_h"] if danger else COLORS["primary_h"],
        text_color=COLORS["on_primary"],
        font=FONT_BOLD, command=accept,
    ).pack(side="right", padx=(8, 0))

    if confirm:
        ctk.CTkButton(
            btns, text=cancel_text, width=120, height=40,
            fg_color=COLORS["surface2"], hover_color=COLORS["border"],
            text_color=COLORS["text"], font=FONT,
            command=dialog._cancel,
        ).pack(side="right")

    dialog.bind("<Return>", lambda _e: accept())
    dialog.wait_window()
    return bool(dialog.result)


def show_info(parent, title: str, message: str) -> None:
    _message(parent, title, message, confirm=False, ok_text="Entendido")


def show_error(parent, title: str, message: str) -> None:
    _message(parent, title, message, danger=True, confirm=False,
             ok_text="Entendido")


def ask_confirm(parent, title: str, message: str, danger: bool = False,
                ok_text: str = "Aceptar") -> bool:
    return _message(parent, title, message, danger=danger, confirm=True,
                    ok_text=ok_text)


def ask_string(parent, title: str, message: str, initial: str = "",
               placeholder: str = "") -> str | None:
    dialog = _Dialog(parent, title, 480, 260)

    ctk.CTkLabel(
        dialog, text=message, font=FONT, text_color=COLORS["text"],
        anchor="w", justify="left", wraplength=420,
    ).pack(fill="x", padx=24, pady=(26, 10))

    entry = ctk.CTkEntry(
        dialog, height=42, font=FONT,
        placeholder_text=placeholder,
    )
    entry.pack(fill="x", padx=24)
    if initial:
        entry.insert(0, initial)
    entry.select_range(0, "end")
    entry.focus_set()

    def accept():
        dialog._close_with(entry.get().strip())

    def on_return(_event):
        accept()
        return "break"

    btns = ctk.CTkFrame(dialog, fg_color="transparent")
    btns.pack(fill="x", padx=24, pady=(18, 20), side="bottom")

    ctk.CTkButton(
        btns, text="Aceptar", width=140, height=40,
        fg_color=COLORS["primary"], hover_color=COLORS["primary_h"],
        text_color=COLORS["on_primary"],
        font=FONT_BOLD, command=accept,
    ).pack(side="right", padx=(8, 0))
    ctk.CTkButton(
        btns, text="Cancelar", width=120, height=40,
        fg_color=COLORS["surface2"], hover_color=COLORS["border"],
        text_color=COLORS["text"], font=FONT,
        command=dialog._cancel,
    ).pack(side="right")

    entry.bind("<Return>", on_return)
    dialog.bind("<Return>", lambda _e: accept())
    dialog.wait_window()
    return dialog.result


def show_details(parent, title: str, text: str, danger: bool = True) -> None:
    """Dialogo con texto largo (por ejemplo, la salida de yt-dlp)."""
    dialog = _Dialog(parent, title, 700, 480)
    accent = COLORS["danger"] if danger else COLORS["primary"]

    ctk.CTkLabel(
        dialog, text=title, font=FONT_SECTION, text_color=accent, anchor="w",
    ).pack(fill="x", padx=24, pady=(20, 8))

    box = ctk.CTkTextbox(
        dialog, font=FONT_SMALL, wrap="word",
        fg_color=COLORS["surface2"], text_color=COLORS["text"],
        border_width=0,
    )
    box.pack(fill="both", expand=True, padx=24, pady=(0, 12))
    box.insert("1.0", text or "(sin detalle)")
    box.configure(state="disabled")

    btns = ctk.CTkFrame(dialog, fg_color="transparent")
    btns.pack(fill="x", padx=24, pady=(0, 18))
    ctk.CTkButton(
        btns, text="Cerrar", width=120, height=38,
        fg_color=COLORS["surface2"], hover_color=COLORS["border"],
        text_color=COLORS["text"], font=FONT,
        command=lambda: dialog._close_with(None),
    ).pack(side="right")

    dialog.bind("<Return>", lambda _e: dialog._close_with(None))
    dialog.wait_window()


class UpdateDialog(ctk.CTkToplevel):
    def __init__(self, parent, info, updater):
        super().__init__(parent)
        self.title("Actualizacion disponible")
        self.geometry("560x380")
        self.transient(parent)
        self.grab_set()
        self.configure(fg_color=COLORS["bg"])

        self.info = info
        self.updater = updater

        ctk.CTkLabel(self, text=f"Nueva version: {info.app_version}",
                     font=FONT_SECTION, text_color=COLORS["primary"]).pack(
            anchor="w", padx=24, pady=(24, 10))

        ctk.CTkLabel(self, text=info.changelog or "Sin notas de version.",
                     font=FONT, text_color=COLORS["text"],
                     justify="left", wraplength=500).pack(
            anchor="w", padx=24, pady=(0, 14))

        self.status = ctk.CTkLabel(self, text="", font=FONT_SMALL,
                                   text_color=COLORS["text_dim"])
        self.status.pack(anchor="w", padx=24)

        self.bar = ctk.CTkProgressBar(self, fg_color=COLORS["surface2"],
                                      progress_color=COLORS["primary"], height=7)
        self.bar.pack(fill="x", padx=24, pady=10)
        self.bar.set(0)

        btns = ctk.CTkFrame(self, fg_color="transparent")
        btns.pack(fill="x", padx=24, pady=(10, 24))
        ctk.CTkButton(btns, text="Descargar e instalar",
                      fg_color=COLORS["primary"], hover_color=COLORS["primary_h"],
                      text_color=COLORS["on_primary"],
                      font=FONT_BOLD, width=210, height=40,
                      command=self._download).pack(side="left")
        ctk.CTkButton(btns, text="Mas tarde",
                      fg_color=COLORS["surface2"], hover_color=COLORS["border"],
                      font=FONT, width=130, height=40,
                      command=self.destroy).pack(side="right")

    def _download(self):
        self.status.configure(text="Descargando...")

        def progress(down, total):
            if total:
                self.after(0, lambda: self.bar.set(down / total))

        def work():
            try:
                self.updater.download_app_update(self.info, progress)
                self.after(0, lambda: self.status.configure(
                    text="Descarga completa. Reinicia la app para aplicar."))
            except Exception as e:
                self.after(0, lambda: self.status.configure(text=f"Error: {e}"))

        threading.Thread(target=work, daemon=True).start()
