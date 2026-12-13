"""Vista de biblioteca local: explora archivos descargados."""
from __future__ import annotations

import os
import threading
from datetime import datetime
from pathlib import Path

import customtkinter as ctk

from app.ui.theme import (
    COLORS, FONT, FONT_BOLD, FONT_SMALL, FONT_HEADER, FONT_SUBTITLE,
    FONT_PILL, FONT_BADGE,
)
from app.ui.widgets.dialogs import ask_confirm, show_error

AUDIO_EXTS = {".mp3", ".m4a", ".opus", ".flac", ".wav", ".ogg",
              ".mp4", ".mkv", ".webm"}
MAX_FILES = 2000
# Tarjetas creadas por ciclo del bucle de eventos: mantiene la ventana fluida.
RENDER_CHUNK = 40
SORT_MODES = ("Más recientes", "Más antiguos", "Nombre A-Z", "Tamaño (mayor)")


class LibraryView(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, fg_color=COLORS["bg"])
        self.app = app
        # Identifica el escaneo vigente: los resultados viejos se descartan.
        self._scan_id = 0
        # Identifica el filtrado/render vigente.
        self._view_id = 0
        self._entries: list[tuple[Path, float, int]] = []
        self._last_path = ""
        self._filter_job = None
        self._build()
        self.after(100, self._scan)

    def _build(self):
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, 16))
        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.pack(side="left")
        ctk.CTkLabel(title_box, text="Biblioteca",
                     font=FONT_HEADER,
                     text_color=COLORS["text"]).pack(anchor="w")
        ctk.CTkLabel(title_box,
                     text="Explora y gestiona lo que ya tienes descargado.",
                     font=FONT_SUBTITLE,
                     text_color=COLORS["text_dim"]).pack(anchor="w", pady=(2, 0))
        self.count_label = ctk.CTkLabel(
            header, text="", font=FONT_PILL,
            text_color=COLORS["text_dim"], fg_color=COLORS["surface2"],
            corner_radius=20,
        )
        self.count_label.pack(side="right", ipadx=12, ipady=5)

        bar = ctk.CTkFrame(self, fg_color=COLORS["surface"], corner_radius=14,
                           border_width=1, border_color=COLORS["border_soft"])
        bar.pack(fill="x", pady=(0, 10))

        self.path_var = ctk.StringVar(
            value=self.app.config_store.get().default_output_dir
                  or str(Path.home() / "Music" / "MusicaDL")
        )
        entry = ctk.CTkEntry(bar, textvariable=self.path_var, height=42,
                             font=FONT)
        entry.pack(side="left", fill="x", expand=True, padx=(14, 8), pady=12)
        entry.bind("<Return>", lambda _e: self._scan())

        ctk.CTkButton(bar, text="Examinar", width=120, height=42,
                      fg_color=COLORS["surface2"], hover_color=COLORS["border"],
                      font=FONT, command=self._browse).pack(
            side="left", padx=(0, 8), pady=12)
        self.scan_btn = ctk.CTkButton(
            bar, text="Escanear", width=120, height=42,
            fg_color=COLORS["primary"], hover_color=COLORS["primary_h"],
            text_color=COLORS["on_primary"],
            font=FONT, command=self._scan)
        self.scan_btn.pack(side="left", padx=(0, 14), pady=12)

        filters = ctk.CTkFrame(self, fg_color="transparent")
        filters.pack(fill="x", pady=(0, 10))

        self.search_var = ctk.StringVar()
        self.search_entry = ctk.CTkEntry(
            filters, textvariable=self.search_var,
            placeholder_text="Buscar por nombre...",
            height=38, font=FONT,
        )
        self.search_entry.pack(side="left", fill="x", expand=True)
        self.search_var.trace_add("write", lambda *_a: self._schedule_filter())

        self.sort_menu = ctk.CTkOptionMenu(
            filters, values=list(SORT_MODES), width=190, height=38,
            font=FONT, dynamic_resizing=False,
            command=lambda _v: self._apply_filter(),
        )
        self.sort_menu.set(SORT_MODES[0])
        self.sort_menu.pack(side="left", padx=(8, 0))

        self.list_frame = ctk.CTkScrollableFrame(self, fg_color=COLORS["bg"])
        self.list_frame.pack(fill="both", expand=True)

    def _browse(self):
        from tkinter import filedialog

        d = filedialog.askdirectory(initialdir=self.path_var.get())
        if d:
            self.path_var.set(d)
            self._scan()

    # --------------------------------------------------------------- escaneo
    def _scan(self):
        path = Path(self.path_var.get())
        self._scan_id += 1
        scan_id = self._scan_id

        for w in self.list_frame.winfo_children():
            w.destroy()
        self.count_label.configure(text="Escaneando...")
        try:
            self.scan_btn.configure(state="disabled", text="Escaneando...")
        except Exception:
            pass

        def work():
            entries: list[tuple[Path, float, int]] = []
            error = ""
            if not path.exists():
                error = "La carpeta no existe."
            else:
                try:
                    for f in path.rglob("*"):
                        try:
                            if f.is_file() and f.suffix.lower() in AUDIO_EXTS:
                                stat = f.stat()
                                entries.append((f, stat.st_mtime, stat.st_size))
                        except OSError:
                            continue
                    entries.sort(key=lambda e: e[1], reverse=True)
                    entries = entries[:MAX_FILES]
                except OSError as e:
                    error = f"No se pudo leer la carpeta: {e}"

            try:
                self.after(0, lambda: self._show(entries, path, error, scan_id))
            except Exception:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _show(self, entries: list[tuple[Path, float, int]], path: Path,
              error: str, scan_id: int):
        if scan_id != self._scan_id or not self.winfo_exists():
            return
        try:
            self.scan_btn.configure(state="normal", text="Escanear")
        except Exception:
            pass

        if error:
            self._entries = []
            self._last_path = str(path)
            self.count_label.configure(text=error)
            self._empty_card(error, "Revisa la ruta o elige otra carpeta.")
            return

        self._entries = entries
        self._last_path = str(path)
        self._apply_filter()

    # ---------------------------------------------------------- filtro/orden
    def _schedule_filter(self):
        """Espera a que el usuario deje de escribir antes de filtrar."""
        if self._filter_job is not None:
            try:
                self.after_cancel(self._filter_job)
            except Exception:
                pass
        try:
            self._filter_job = self.after(150, self._apply_filter)
        except Exception:
            self._filter_job = None

    def _apply_filter(self):
        self._filter_job = None
        self._view_id += 1
        view_id = self._view_id
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return

        for w in self.list_frame.winfo_children():
            w.destroy()

        query = self.search_var.get().strip().lower()
        entries = [
            e for e in self._entries
            if not query or query in e[0].name.lower()
        ]
        mode = self.sort_menu.get()
        if mode == "Más antiguos":
            entries.sort(key=lambda e: e[1])
        elif mode == "Nombre A-Z":
            entries.sort(key=lambda e: e[0].name.lower())
        elif mode == "Tamaño (mayor)":
            entries.sort(key=lambda e: e[2], reverse=True)
        else:
            entries.sort(key=lambda e: e[1], reverse=True)

        total = len(self._entries)
        if not entries:
            text = "No hay archivos de audio o video."
            if query:
                text = "Ningún archivo coincide con la búsqueda."
            self._empty_card(text, "Pulsa Escanear para actualizar la lista.")
            self.count_label.configure(text=f"0 de {total} archivo(s)")
            return

        if query or len(entries) != total:
            count = f"{len(entries)} de {total} archivo(s) en {self._last_path}"
        else:
            count = f"{total} archivo(s) en {self._last_path}"
        self.count_label.configure(text=count)
        self._render(entries, 0, view_id)

    def _render(self, entries: list[tuple[Path, float, int]], start: int,
                view_id: int):
        if view_id != self._view_id or not self.winfo_exists():
            return
        end = min(start + RENDER_CHUNK, len(entries))
        for item in entries[start:end]:
            try:
                self._add_row(item)
            except Exception:
                continue
        if end < len(entries):
            self.after(1, lambda: self._render(entries, end, view_id))

    def _empty_card(self, title: str, hint: str):
        card = ctk.CTkFrame(
            self.list_frame, fg_color=COLORS["surface"], corner_radius=16,
            border_width=1, border_color=COLORS["border_soft"],
        )
        card.pack(fill="x", pady=20, padx=2)
        ctk.CTkLabel(card, text="♪", font=("Segoe UI", 34),
                     text_color=COLORS["primary"]).pack(pady=(24, 2))
        ctk.CTkLabel(card, text=title, font=FONT_BOLD,
                     text_color=COLORS["text"]).pack()
        ctk.CTkLabel(card, text=hint, font=FONT,
                     text_color=COLORS["text_dim"]).pack(pady=(4, 24))

    def _add_row(self, item: tuple[Path, float, int]):
        path, mtime, size = item
        row = ctk.CTkFrame(self.list_frame, fg_color=COLORS["surface"],
                           corner_radius=12, border_width=1,
                           border_color=COLORS["border_soft"])
        row.pack(fill="x", pady=3, padx=2)

        ext = path.suffix.lower().lstrip(".") or "?"
        chip = ctk.CTkLabel(
            row, text=ext.upper(), font=FONT_BADGE,
            text_color=COLORS["primary"], fg_color=COLORS["copper_soft"],
            corner_radius=6, width=52, height=24,
        )
        chip.pack(side="left", padx=(12, 10))

        name = ctk.CTkLabel(row, text=path.name, font=FONT,
                            text_color=COLORS["text"], anchor="w")
        name.pack(side="left", fill="x", expand=True, padx=(0, 10), pady=10)

        folder_btn = ctk.CTkButton(
            row, text="Carpeta", width=90, height=30,
            fg_color="transparent", hover_color=COLORS["surface2"],
            text_color=COLORS["text_dim"], font=FONT_SMALL,
            command=lambda p=path: self._open_folder(p),
        )
        folder_btn.pack(side="right", padx=(0, 14))

        delete_btn = ctk.CTkButton(
            row, text="Borrar", width=80, height=30,
            fg_color="transparent", hover_color=COLORS["danger"],
            text_color=COLORS["danger"], font=FONT_SMALL,
            command=lambda p=path: self._delete_file(p),
        )
        delete_btn.pack(side="right", padx=(0, 4))

        try:
            when = datetime.fromtimestamp(mtime).strftime("%d/%m/%Y")
        except (OSError, ValueError):
            when = ""
        meta_text = f"{_human_size(size)}  ·  {when}" if when else _human_size(size)
        meta = ctk.CTkLabel(row, text=meta_text, font=FONT_SMALL,
                            text_color=COLORS["text_dim"])
        meta.pack(side="right", padx=(0, 14))

        row.bind("<Button-1>", lambda e, p=path: os.startfile(str(p)))
        name.bind("<Button-1>", lambda e, p=path: os.startfile(str(p)))
        chip.bind("<Button-1>", lambda e, p=path: os.startfile(str(p)))
        meta.bind("<Button-1>", lambda e, p=path: os.startfile(str(p)))

    def _open_folder(self, path: Path):
        try:
            os.startfile(str(path.parent))
        except OSError as e:
            show_error(self, "No se pudo abrir",
                       f"No se pudo abrir la carpeta:\n{e}")

    def _delete_file(self, path: Path):
        if not ask_confirm(
            self, "Borrar archivo",
            f"¿Borrar «{path.name}»?\n\nEsta acción no se puede deshacer.",
            danger=True, ok_text="Borrar",
        ):
            return
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError as e:
            show_error(self, "No se pudo borrar",
                       f"No se pudo borrar el archivo:\n{e}\n\n"
                       "Puede estar abierto o en uso.")
            return
        self._entries = [entry for entry in self._entries if entry[0] != path]
        self._apply_filter()


def _human_size(n: int) -> str:
    value = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024:
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB"
