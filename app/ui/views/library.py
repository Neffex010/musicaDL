"""Vista de biblioteca local: explora archivos descargados."""
from __future__ import annotations

import os
import customtkinter as ctk
from pathlib import Path

from app.ui.theme import COLORS, FONT, FONT_SMALL, FONT_BOLD, FONT_HEADER


class LibraryView(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, fg_color=COLORS["bg"])
        self.app = app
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
        ctk.CTkEntry(bar, textvariable=self.path_var, height=42, font=FONT
                     ).pack(side="left", fill="x", expand=True, padx=(14, 8), pady=12)
        ctk.CTkButton(bar, text="Examinar", width=120, height=42,
                      fg_color=COLORS["surface2"], hover_color=COLORS["border"],
                      font=FONT, command=self._browse).pack(side="left", padx=(0, 8), pady=12)
        ctk.CTkButton(bar, text="Escanear", width=120, height=42,
                      fg_color=COLORS["primary"], hover_color=COLORS["primary_h"],
                      text_color=COLORS["on_primary"],
                      font=FONT_BOLD, command=self._scan).pack(side="left", padx=(0, 14), pady=12)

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

    def _scan(self):
        for w in self.list_frame.winfo_children():
            w.destroy()
        p = Path(self.path_var.get())
        if not p.exists():
            ctk.CTkLabel(self.list_frame, text="La carpeta no existe.",
                         font=FONT, text_color=COLORS["text_dim"]).pack(pady=20)
            return

        exts = {".mp3", ".m4a", ".opus", ".flac", ".wav", ".ogg", ".mp4", ".mkv", ".webm"}
        files = sorted([f for f in p.rglob("*") if f.suffix.lower() in exts],
                       key=lambda x: x.stat().st_mtime, reverse=True)

        for f in files[:500]:
            row = ctk.CTkFrame(self.list_frame, fg_color=COLORS["surface"], corner_radius=10)
            row.pack(fill="x", pady=3, padx=2)
            name = ctk.CTkLabel(row, text=f.name, font=FONT,
                                text_color=COLORS["text"], anchor="w")
            name.pack(side="left", fill="x", expand=True, padx=14, pady=10)
            size = ctk.CTkLabel(row, text=_human_size(f.stat().st_size),
                                font=FONT_SMALL, text_color=COLORS["text_dim"])
            size.pack(side="right", padx=(0, 14))
            row.bind("<Button-1>", lambda e, p=f: os.startfile(str(p)))
            name.bind("<Button-1>", lambda e, p=f: os.startfile(str(p)))

        self.count_label.configure(text=f"{len(files)} archivo(s) en {p}")


def _human_size(n: int) -> str:
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {u}"
        n /= 1024
    return f"{n:.1f} TB"
