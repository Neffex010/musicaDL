"""Vista de biblioteca local: explora archivos descargados."""
from __future__ import annotations

import os
import threading
from pathlib import Path

import customtkinter as ctk

from app.ui.theme import COLORS, FONT, FONT_SMALL, FONT_BOLD, FONT_HEADER

AUDIO_EXTS = {".mp3", ".m4a", ".opus", ".flac", ".wav", ".ogg",
              ".mp4", ".mkv", ".webm"}
MAX_FILES = 500
# Tarjetas creadas por ciclo del bucle de eventos: mantiene la ventana fluida.
RENDER_CHUNK = 40


class LibraryView(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, fg_color=COLORS["bg"])
        self.app = app
        # Identifica el escaneo vigente: los resultados viejos se descartan.
        self._scan_id = 0
        self._build()
        self.after(100, self._scan)

    def _build(self):
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, 16))
        ctk.CTkLabel(header, text="Biblioteca",
                     font=FONT_HEADER,
                     text_color=COLORS["text"]).pack(side="left")

        bar = ctk.CTkFrame(self, fg_color=COLORS["surface"], corner_radius=12)
        bar.pack(fill="x", pady=(0, 14))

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
            font=FONT_BOLD, command=self._scan)
        self.scan_btn.pack(side="left", padx=(0, 14), pady=12)

        self.list_frame = ctk.CTkScrollableFrame(self, fg_color=COLORS["bg"])
        self.list_frame.pack(fill="both", expand=True)

        self.count_label = ctk.CTkLabel(self, text="", font=FONT_SMALL,
                                        text_color=COLORS["text_dim"])
        self.count_label.pack(pady=(8, 0))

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
            files: list[Path] = []
            error = ""
            if not path.exists():
                error = "La carpeta no existe."
            else:
                try:
                    entries: list[tuple[float, Path]] = []
                    for f in path.rglob("*"):
                        try:
                            if f.is_file() and f.suffix.lower() in AUDIO_EXTS:
                                entries.append((f.stat().st_mtime, f))
                        except OSError:
                            continue
                    entries.sort(reverse=True)
                    files = [f for _, f in entries[:MAX_FILES]]
                except OSError as e:
                    error = f"No se pudo leer la carpeta: {e}"

            try:
                self.after(0, lambda: self._show(files, path, error, scan_id))
            except Exception:
                pass

        threading.Thread(target=work, daemon=True).start()

    def _show(self, files: list[Path], path: Path, error: str, scan_id: int):
        if scan_id != self._scan_id or not self.winfo_exists():
            return
        try:
            self.scan_btn.configure(state="normal", text="Escanear")
        except Exception:
            pass

        if error:
            ctk.CTkLabel(self.list_frame, text=error, font=FONT,
                         text_color=COLORS["text_dim"]).pack(pady=20)
            self.count_label.configure(text=error)
            return

        self.count_label.configure(text=f"{len(files)} archivo(s) en {path}")
        if not files:
            ctk.CTkLabel(self.list_frame,
                         text="No se encontraron archivos de audio o video.",
                         font=FONT, text_color=COLORS["text_dim"]).pack(pady=20)
            return
        self._render(files, 0, scan_id)

    def _render(self, files: list[Path], start: int, scan_id: int):
        if scan_id != self._scan_id or not self.winfo_exists():
            return
        end = min(start + RENDER_CHUNK, len(files))
        for f in files[start:end]:
            try:
                self._add_row(f)
            except Exception:
                continue
        if end < len(files):
            self.after(1, lambda: self._render(files, end, scan_id))

    def _add_row(self, f: Path):
        row = ctk.CTkFrame(self.list_frame, fg_color=COLORS["surface"],
                           corner_radius=10)
        row.pack(fill="x", pady=3, padx=2)
        name = ctk.CTkLabel(row, text=f.name, font=FONT,
                            text_color=COLORS["text"], anchor="w")
        name.pack(side="left", fill="x", expand=True, padx=14, pady=10)
        try:
            size_text = _human_size(f.stat().st_size)
        except OSError:
            size_text = ""
        size = ctk.CTkLabel(row, text=size_text,
                            font=FONT_SMALL, text_color=COLORS["text_dim"])
        size.pack(side="right", padx=(0, 14))
        row.bind("<Button-1>", lambda e, p=f: os.startfile(str(p)))
        name.bind("<Button-1>", lambda e, p=f: os.startfile(str(p)))


def _human_size(n: int) -> str:
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {u}"
        n /= 1024
    return f"{n:.1f} TB"
