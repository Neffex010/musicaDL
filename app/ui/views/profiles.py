"""Editor visual de perfiles de descarga."""

from __future__ import annotations

import customtkinter as ctk
from copy import deepcopy

from app.ui.theme import (
    COLORS, FONT, FONT_BOLD, FONT_SMALL, FONT_HEADER, FONT_SUBTITLE,
)
from app.ui.widgets.dialogs import (
    ask_confirm, ask_string, show_error, show_info,
)
from app.core.profiles import DownloadProfile


class ProfilesView(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, fg_color=COLORS["bg"])
        self.app = app
        self.current: DownloadProfile | None = None
        # Copia del formulario al abrirlo, para saber si hay cambios sin guardar.
        self._snapshot: DownloadProfile | None = None
        self._build()
        self._refresh_list()

    def _build(self):
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, 16))
        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.pack(side="left")
        ctk.CTkLabel(
            title_box,
            text="Perfiles de descarga",
            font=FONT_HEADER,
            text_color=COLORS["text"],
        ).pack(anchor="w")
        ctk.CTkLabel(
            title_box,
            text="Guarda combinaciones de formato, calidad y carpeta.",
            font=FONT_SUBTITLE,
            text_color=COLORS["text_dim"],
        ).pack(anchor="w", pady=(2, 0))
        ctk.CTkButton(
            header,
            text="+ Nuevo perfil",
            width=140,
            height=38,
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_h"],
            text_color=COLORS["on_primary"],
            font=FONT_BOLD,
            command=self._new_profile,
        ).pack(side="right")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)

        # Lista izquierda
        left = ctk.CTkFrame(
            body, fg_color=COLORS["surface"], corner_radius=14, width=280,
            border_width=1, border_color=COLORS["border_soft"],
        )
        left.grid(row=0, column=0, sticky="nsw", padx=(0, 12))
        left.grid_propagate(False)
        left.configure(width=280)

        ctk.CTkLabel(
            left, text="Perfiles", font=FONT_BOLD, text_color=COLORS["text"]
        ).pack(anchor="w", padx=14, pady=(14, 8))
        self.list_frame = ctk.CTkScrollableFrame(left, fg_color="transparent")
        self.list_frame.pack(fill="both", expand=True, padx=8, pady=(0, 10))

        # Editor derecha
        right = ctk.CTkFrame(
            body, fg_color=COLORS["surface"], corner_radius=14,
            border_width=1, border_color=COLORS["border_soft"],
        )
        right.grid(row=0, column=1, sticky="nsew")
        right.columnconfigure(1, weight=1)

        ctk.CTkLabel(
            right, text="Editor de perfil", font=FONT_BOLD,
            text_color=COLORS["text"],
        ).grid(row=0, column=0, columnspan=3, sticky="w", padx=18, pady=(14, 10))

        self.editor = ctk.CTkScrollableFrame(right, fg_color="transparent")
        self.editor.grid(
            row=1, column=0, columnspan=3, sticky="nsew", padx=10, pady=(0, 10)
        )
        self.editor.grid_columnconfigure(1, weight=1)
        right.rowconfigure(1, weight=1)

        self._list_buttons: dict[str, ctk.CTkButton] = {}
        self._build_empty_editor()

    def _refresh_list(self):
        for w in self.list_frame.winfo_children():
            w.destroy()
        self._list_buttons = {}
        default = self.app.config_store.get().default_profile
        for name in self.app.profile_store.list_names():
            is_default = name == default
            label = f"★  {name}" if is_default else name
            if len(label) > 27:
                label = label[:26].rstrip() + "…"
            btn = ctk.CTkButton(
                self.list_frame,
                text=label,
                anchor="w",
                fg_color="transparent",
                hover_color=COLORS["surface2"],
                text_color=COLORS["text"],
                font=FONT,
                height=38,
                corner_radius=8,
                command=lambda n=name: self._select(n),
            )
            btn.pack(fill="x", pady=2)
            self._list_buttons[name] = btn
        self._apply_list_selection()

    def _apply_list_selection(self):
        current = self.current.name if self.current else None
        for name, btn in self._list_buttons.items():
            selected = name == current
            try:
                btn.configure(
                    fg_color=COLORS["surface2"] if selected else "transparent",
                    text_color=COLORS["primary"] if selected else COLORS["text"],
                    font=FONT_BOLD if selected else FONT,
                )
            except Exception:
                pass

    def _select(self, name: str):
        p = self.app.profile_store.get(name)
        if p:
            self.current = deepcopy(p)
            self._apply_list_selection()
            self._build_editor()

    def _new_profile(self):
        name = ask_string(
            self, "Nuevo perfil", "Nombre del perfil:", placeholder="Mi perfil",
        )
        if not name:
            return
        name = name.strip()
        if not name:
            return
        if self.app.profile_store.get(name):
            show_error(self, "Ya existe", "Ya existe un perfil con ese nombre.")
            return
        base = (
            self.current
            or self.app.profile_store.get(self.app.config_store.get().default_profile)
            or DownloadProfile(name=name)
        )
        new = deepcopy(base)
        new.name = name
        self.app.profile_store.add(new)
        self.current = new
        self._refresh_list()
        self._build_editor()
        self._refresh_downloads_menu(new.name)

    def _build_empty_editor(self):
        for w in self.editor.winfo_children():
            w.destroy()
        ctk.CTkLabel(
            self.editor, text="♪", font=("Segoe UI", 40),
            text_color=COLORS["primary"],
        ).pack(pady=(46, 6))
        ctk.CTkLabel(
            self.editor,
            text="Selecciona un perfil de la izquierda.",
            font=FONT_BOLD,
            text_color=COLORS["text"],
        ).pack()
        ctk.CTkLabel(
            self.editor,
            text="O crea uno nuevo con «+ Nuevo perfil».",
            font=FONT_SMALL,
            text_color=COLORS["text_dim"],
        ).pack(pady=(4, 40))

    def _build_editor(self):
        for w in self.editor.winfo_children():
            w.destroy()
        p = self.current
        if not p:
            return
        row = 0

        # Nombre
        ctk.CTkLabel(
            self.editor, text="Nombre:", font=FONT, text_color=COLORS["text"]
        ).grid(row=row, column=0, sticky="w", padx=8, pady=6)
        self.e_name = ctk.CTkEntry(self.editor, font=FONT, width=120)
        self.e_name.insert(0, p.name)
        self.e_name.grid(row=row, column=1, sticky="ew", padx=8, pady=6)
        row += 1

        # Output dir
        ctk.CTkLabel(
            self.editor, text="Carpeta de salida:", font=FONT, text_color=COLORS["text"]
        ).grid(row=row, column=0, sticky="w", padx=8, pady=6)
        self.e_out = ctk.CTkEntry(self.editor, font=FONT, width=120)
        self.e_out.insert(0, p.output_dir)
        self.e_out.grid(row=row, column=1, sticky="ew", padx=8, pady=6)
        row += 1

        # Plantilla
        ctk.CTkLabel(
            self.editor, text="Plantilla archivo:", font=FONT, text_color=COLORS["text"]
        ).grid(row=row, column=0, sticky="w", padx=8, pady=6)
        self.e_tmpl = ctk.CTkEntry(self.editor, font=FONT, width=120)
        self.e_tmpl.insert(0, p.filename_template)
        self.e_tmpl.grid(row=row, column=1, sticky="ew", padx=8, pady=6)
        row += 1

        # Separador
        ctk.CTkFrame(self.editor, height=1, fg_color=COLORS["border"]).grid(
            row=row, column=0, columnspan=3, sticky="ew", pady=10
        )
        row += 1
        ctk.CTkLabel(
            self.editor, text="Audio", font=FONT_BOLD, text_color=COLORS["primary"]
        ).grid(row=row, column=0, sticky="w", padx=8, pady=(4, 6))
        row += 1

        # Extract audio
        self.v_extract = ctk.BooleanVar(value=p.extract_audio)
        ctk.CTkCheckBox(
            self.editor,
            text="Extraer audio",
            variable=self.v_extract,
            font=FONT,
            text_color=COLORS["text"],
        ).grid(row=row, column=0, columnspan=2, sticky="w", padx=8, pady=4)
        row += 1

        # Formato
        ctk.CTkLabel(
            self.editor, text="Formato:", font=FONT, text_color=COLORS["text"]
        ).grid(row=row, column=0, sticky="w", padx=8, pady=6)
        self.e_fmt = ctk.CTkOptionMenu(
            self.editor,
            values=["mp3", "m4a", "opus", "flac", "wav", "best"],
            font=FONT,
            width=160,
        )
        self.e_fmt.set(p.audio_format)
        self.e_fmt.grid(row=row, column=1, sticky="w", padx=8, pady=6)
        row += 1

        # Calidad
        ctk.CTkLabel(
            self.editor,
            text="Calidad (0=mejor, 10=peor):",
            font=FONT,
            text_color=COLORS["text"],
        ).grid(row=row, column=0, sticky="w", padx=8, pady=6)
        self.e_qual = ctk.CTkEntry(self.editor, font=FONT, width=160)
        self.e_qual.insert(0, p.audio_quality)
        self.e_qual.grid(row=row, column=1, sticky="w", padx=8, pady=6)
        row += 1

        # Separador
        ctk.CTkFrame(self.editor, height=1, fg_color=COLORS["border"]).grid(
            row=row, column=0, columnspan=3, sticky="ew", pady=10
        )
        row += 1
        ctk.CTkLabel(
            self.editor, text="Metadatos", font=FONT_BOLD, text_color=COLORS["primary"]
        ).grid(row=row, column=0, sticky="w", padx=8, pady=(4, 6))
        row += 1

        self.v_thumb = ctk.BooleanVar(value=p.embed_thumbnail)
        ctk.CTkCheckBox(
            self.editor,
            text="Incrustar portada",
            variable=self.v_thumb,
            font=FONT,
            text_color=COLORS["text"],
        ).grid(row=row, column=0, columnspan=2, sticky="w", padx=8, pady=4)
        row += 1

        self.v_meta = ctk.BooleanVar(value=p.embed_metadata)
        ctk.CTkCheckBox(
            self.editor,
            text="Incrustar metadatos",
            variable=self.v_meta,
            font=FONT,
            text_color=COLORS["text"],
        ).grid(row=row, column=0, columnspan=2, sticky="w", padx=8, pady=4)
        row += 1

        self.v_subs = ctk.BooleanVar(value=p.embed_subs)
        ctk.CTkCheckBox(
            self.editor,
            text="Incrustar subtítulos",
            variable=self.v_subs,
            font=FONT,
            text_color=COLORS["text"],
        ).grid(row=row, column=0, columnspan=2, sticky="w", padx=8, pady=4)
        row += 1

        # Separador
        ctk.CTkFrame(self.editor, height=1, fg_color=COLORS["border"]).grid(
            row=row, column=0, columnspan=3, sticky="ew", pady=10
        )
        row += 1
        ctk.CTkLabel(
            self.editor, text="Red", font=FONT_BOLD, text_color=COLORS["primary"]
        ).grid(row=row, column=0, sticky="w", padx=8, pady=(4, 6))
        row += 1

        ctk.CTkLabel(
            self.editor,
            text="Límite de velocidad:",
            font=FONT,
            text_color=COLORS["text"],
        ).grid(row=row, column=0, sticky="w", padx=8, pady=6)
        self.e_rate = ctk.CTkEntry(
            self.editor, font=FONT, width=160, placeholder_text="ej: 1M, 500K"
        )
        self.e_rate.insert(0, p.rate_limit)
        self.e_rate.grid(row=row, column=1, sticky="w", padx=8, pady=6)
        row += 1

        ctk.CTkLabel(
            self.editor, text="Proxy:", font=FONT, text_color=COLORS["text"]
        ).grid(row=row, column=0, sticky="w", padx=8, pady=6)
        self.e_proxy = ctk.CTkEntry(self.editor, font=FONT, width=120)
        self.e_proxy.insert(0, p.proxy)
        self.e_proxy.grid(row=row, column=1, sticky="ew", padx=8, pady=6)
        row += 1

        ctk.CTkLabel(
            self.editor,
            text="Cookies del navegador:",
            font=FONT,
            text_color=COLORS["text"],
        ).grid(row=row, column=0, sticky="w", padx=8, pady=6)
        self.e_cookies = ctk.CTkOptionMenu(
            self.editor,
            values=["", "chrome", "edge", "firefox", "brave", "opera"],
            font=FONT,
            width=160,
        )
        self.e_cookies.set(p.cookies_from_browser)
        self.e_cookies.grid(row=row, column=1, sticky="w", padx=8, pady=6)
        row += 1

        # Separador
        ctk.CTkFrame(self.editor, height=1, fg_color=COLORS["border"]).grid(
            row=row, column=0, columnspan=3, sticky="ew", pady=10
        )
        row += 1
        ctk.CTkLabel(
            self.editor, text="Avanzado", font=FONT_BOLD, text_color=COLORS["primary"]
        ).grid(row=row, column=0, sticky="w", padx=8, pady=(4, 6))
        row += 1

        self.v_sb = ctk.BooleanVar(value=p.sponsorblock)
        ctk.CTkCheckBox(
            self.editor,
            text="Marcar segmentos SponsorBlock",
            variable=self.v_sb,
            font=FONT,
            text_color=COLORS["text"],
        ).grid(row=row, column=0, columnspan=2, sticky="w", padx=8, pady=4)
        row += 1

        self.v_pl = ctk.BooleanVar(value=p.include_playlist)
        ctk.CTkCheckBox(
            self.editor,
            text="Incluir playlists completas",
            variable=self.v_pl,
            font=FONT,
            text_color=COLORS["text"],
        ).grid(row=row, column=0, columnspan=2, sticky="w", padx=8, pady=4)
        row += 1

        ctk.CTkLabel(
            self.editor,
            text="Args extra (por espacio):",
            font=FONT,
            text_color=COLORS["text"],
        ).grid(row=row, column=0, sticky="w", padx=8, pady=6)
        self.e_extra = ctk.CTkEntry(self.editor, font=FONT, width=120)
        self.e_extra.insert(0, " ".join(p.extra_args))
        self.e_extra.grid(row=row, column=1, sticky="ew", padx=8, pady=6)
        row += 1

        # Botones
        btns = ctk.CTkFrame(self.editor, fg_color="transparent")
        btns.grid(row=row, column=0, columnspan=3, sticky="e", padx=8, pady=(20, 8))

        ctk.CTkButton(
            btns,
            text="Guardar",
            width=110,
            height=36,
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_h"],
            font=FONT_BOLD,
            command=self._save,
        ).pack(side="left", padx=4)
        ctk.CTkButton(
            btns,
            text="Duplicar",
            width=110,
            height=36,
            fg_color=COLORS["surface2"],
            hover_color=COLORS["border"],
            font=FONT,
            command=self._duplicate,
        ).pack(side="left", padx=4)
        ctk.CTkButton(
            btns,
            text="Eliminar",
            width=110,
            height=36,
            fg_color=COLORS["danger"],
            hover_color=COLORS["danger_h"],
            font=FONT,
            command=self._delete,
        ).pack(side="left", padx=4)
        ctk.CTkButton(
            btns,
            text="Marcar como predeterminado",
            width=220,
            height=36,
            fg_color=COLORS["surface2"],
            hover_color=COLORS["border"],
            font=FONT,
            command=self._set_default,
        ).pack(side="left", padx=4)

        self._snapshot = self._collect()

    def _collect(self) -> DownloadProfile | None:
        if not self.current:
            return None
        p = deepcopy(self.current)
        p.name = self.e_name.get().strip()
        p.output_dir = self.e_out.get().strip()
        p.filename_template = self.e_tmpl.get().strip()
        p.extract_audio = self.v_extract.get()
        p.audio_format = self.e_fmt.get()
        p.audio_quality = self.e_qual.get().strip()
        p.embed_thumbnail = self.v_thumb.get()
        p.embed_metadata = self.v_meta.get()
        p.embed_subs = self.v_subs.get()
        p.rate_limit = self.e_rate.get().strip()
        p.proxy = self.e_proxy.get().strip()
        p.cookies_from_browser = self.e_cookies.get()
        p.sponsorblock = self.v_sb.get()
        p.include_playlist = self.v_pl.get()
        p.extra_args = [a for a in self.e_extra.get().split() if a]
        if not p.name:
            return None
        return p

    def _save(self):
        p = self._collect()
        if not p:
            return
        old_name = self.current.name
        if old_name != p.name:
            self.app.profile_store.remove(old_name)
        self.app.profile_store.add(p)
        self.current = p
        self._snapshot = deepcopy(p)
        self._refresh_list()
        self._refresh_downloads_menu(p.name)

    def is_dirty(self) -> bool:
        """True si el formulario difiere de lo guardado al abrirlo."""
        if self.current is None or self._snapshot is None:
            return False
        try:
            p = self._collect()
        except Exception:
            return False
        return p is not None and p != self._snapshot

    def _refresh_downloads_menu(self, preferred: str | None = None):
        """Sincroniza el desplegable de Descargas tras editar perfiles."""
        refresh = getattr(self.app, "refresh_profile_menus", None)
        if callable(refresh):
            try:
                refresh(preferred)
            except Exception:
                pass

    def _duplicate(self):
        p = self._collect()
        if not p:
            return
        new_name = ask_string(
            self, "Duplicar perfil", "Nuevo nombre:",
            initial=f"{p.name} (copia)",
        )
        if not new_name:
            return
        new_name = new_name.strip()
        if not new_name:
            return
        if self.app.profile_store.get(new_name):
            show_error(self, "Ya existe", "Ya existe un perfil con ese nombre.")
            return
        p.name = new_name
        self.app.profile_store.add(p)
        self.current = p
        self._refresh_list()
        self._build_editor()
        self._refresh_downloads_menu(p.name)

    def _delete(self):
        if not self.current:
            return
        if not ask_confirm(
            self, "Eliminar perfil",
            f"¿Eliminar el perfil «{self.current.name}»?",
            danger=True, ok_text="Eliminar",
        ):
            return
        self.app.profile_store.remove(self.current.name)
        self.current = None
        self._snapshot = None
        self._refresh_list()
        self._build_empty_editor()
        self._refresh_downloads_menu()

    def _set_default(self):
        if not self.current:
            return
        self.app.config_store.update(default_profile=self.current.name)
        show_info(
            self, "Perfil predeterminado",
            f"«{self.current.name}» es ahora el perfil por defecto.",
        )
        self._refresh_list()
        self._refresh_downloads_menu(self.current.name)
