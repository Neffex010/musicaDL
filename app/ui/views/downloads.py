"""Vista principal de descargas."""
from __future__ import annotations

import os
import threading
import customtkinter as ctk
from copy import deepcopy
from pathlib import Path

from app.ui.theme import COLORS, FONT, FONT_SMALL, FONT_BOLD, FONT_HEADER
from app.core.queue import Task, Status
from app.ui.widgets.dialogs import show_details, show_error
from app.utils.paths import cache_dir


class DownloadsView(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, fg_color=COLORS["bg"])
        self.app = app
        self.task_widgets: dict[str, dict] = {}
        self.selected: set[str] = set()
        self._thumb_loading: set[str] = set()
        self._thumb_loaded: set[str] = set()
        self._thumb_failed: set[str] = set()
        self._build()
        self._bind_hotkeys()
        self.app.queue.subscribe(self._on_task_update)
        self.after(50, self._sync_existing)

    def _build(self):
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, 16))
        ctk.CTkLabel(header, text="Descargas",
                     font=FONT_HEADER,
                     text_color=COLORS["text"]).pack(side="left")

        bar = ctk.CTkFrame(self, fg_color=COLORS["surface"], corner_radius=12)
        bar.pack(fill="x", pady=(0, 14))

        self.url_entry = ctk.CTkEntry(
            bar, placeholder_text="Pega una URL aqui...",
            height=46, font=FONT,
        )
        self.url_entry.pack(side="left", fill="x", expand=True, padx=(14, 8), pady=12)
        self.url_entry.bind("<Return>", lambda e: self._add_urls())

        self.profile_menu = ctk.CTkOptionMenu(
            bar, values=self.app.profile_store.list_names(),
            width=250, height=46, font=FONT,
        )
        default = self.app.config_store.get().default_profile
        if default in self.app.profile_store.list_names():
            self.profile_menu.set(default)
        self.profile_menu.pack(side="left", padx=(0, 8), pady=12)

        ctk.CTkButton(
            bar, text="Anadir", width=120, height=46,
            fg_color=COLORS["primary"], hover_color=COLORS["primary_h"],
            text_color=COLORS["on_primary"],
            font=FONT_BOLD, command=self._add_urls,
        ).pack(side="left", padx=(0, 8), pady=12)

        ctk.CTkButton(
            bar, text="Pegar", width=90, height=46,
            fg_color=COLORS["surface2"], hover_color=COLORS["border"],
            font=FONT, command=self._paste_urls,
        ).pack(side="left", padx=(0, 14), pady=12)

        tools = ctk.CTkFrame(self, fg_color="transparent")
        tools.pack(fill="x", pady=(0, 10))
        ctk.CTkButton(
            tools, text="Limpiar completadas", width=180, height=36,
            fg_color=COLORS["surface2"], hover_color=COLORS["border"],
            font=FONT_SMALL, command=self._clear_finished,
        ).pack(side="left")
        self.count_label = ctk.CTkLabel(
            tools, text="0 tareas", font=FONT_SMALL, text_color=COLORS["text_dim"]
        )
        self.count_label.pack(side="right")

        self.task_list = ctk.CTkScrollableFrame(
            self, fg_color=COLORS["bg"], corner_radius=0,
        )
        self.task_list.pack(fill="both", expand=True)

    # ------------------------------------------------------------- atajos
    def _bind_hotkeys(self):
        # CTkFrame prohibe bind_all; usamos la ventana Tk raiz.
        try:
            top = self.winfo_toplevel()
        except Exception:
            return
        bindings = (
            ("<Control-v>", self._on_ctrl_v),
            ("<Control-Return>", self._on_ctrl_enter),
            ("<Control-KP_Enter>", self._on_ctrl_enter),
            ("<Delete>", self._on_delete),
            ("<Control-l>", self._on_ctrl_l),
        )
        for sequence, handler in bindings:
            try:
                top.bind_all(sequence, handler)
            except Exception:
                pass

    def destroy(self):
        try:
            top = self.winfo_toplevel()
            for sequence in ("<Control-v>", "<Control-Return>",
                             "<Control-KP_Enter>", "<Delete>", "<Control-l>"):
                try:
                    top.unbind_all(sequence)
                except Exception:
                    pass
        except Exception:
            pass
        super().destroy()

    def _hotkeys_active(self, event=None) -> bool:
        try:
            if not (self.winfo_exists() and self.winfo_ismapped()):
                return False
            # Ignorar eventos de dialogos u otras ventanas Toplevel.
            if event is not None:
                widget = getattr(event, "widget", None)
                if widget is not None:
                    if widget.winfo_toplevel() is not self.winfo_toplevel():
                        return False
            return True
        except Exception:
            return False

    def _focus_in(self, widget) -> bool:
        """True si el foco esta en ``widget`` o en un hijo interno (CTkEntry)."""
        try:
            focused = self.focus_get()
        except Exception:
            return False
        while focused is not None:
            if focused is widget:
                return True
            focused = getattr(focused, "master", None)
        return False

    def _on_ctrl_v(self, event=None):
        if not self._hotkeys_active(event):
            return None
        # Si el foco esta en el campo URL, dejamos que Tk haga el pegado normal.
        if self._focus_in(self.url_entry):
            return None
        try:
            clip = self.clipboard_get()
        except Exception:
            return "break"
        clip = (clip or "").strip()
        if not clip:
            return "break"
        self.url_entry.delete(0, "end")
        self.url_entry.insert(0, clip)
        self._add_urls()
        return "break"

    def _on_ctrl_enter(self, event=None):
        if not self._hotkeys_active(event):
            return None
        self._add_urls()
        return "break"

    def _on_delete(self, event=None):
        if not self._hotkeys_active(event):
            return None
        # Delete dentro del campo URL debe seguir borrando texto.
        if self._focus_in(self.url_entry):
            return None
        if not self.selected:
            return None
        for task_id in list(self.selected):
            self.app.queue.cancel(task_id)
        self._clear_selection()
        return "break"

    def _on_ctrl_l(self, event=None):
        if not self._hotkeys_active(event):
            return None
        self._clear_finished()
        return "break"

    # ------------------------------------------------------------ acciones
    def _add_urls(self):
        text = self.url_entry.get().strip()
        if not text:
            return
        urls = [u.strip() for u in text.split() if u.strip()]
        self.add_urls(urls)
        self.url_entry.delete(0, "end")

    def add_urls(self, urls: list[str] | str):
        """Anade URLs a la cola con el perfil seleccionado en la vista."""
        if isinstance(urls, str):
            urls = [urls]
        urls = [u.strip() for u in urls if u and u.strip()]
        if not urls:
            return

        profile_name = self.profile_menu.get()
        profile = self.app.profile_store.get(profile_name)
        if not profile:
            show_error(
                self, "Perfil no disponible",
                "El perfil seleccionado ya no existe. Elige otro perfil "
                "en la lista antes de anadir descargas.",
            )
            self.refresh_profiles()
            return

        if not profile.output_dir:
            profile = deepcopy(profile)
            cfg = self.app.config_store.get()
            profile.output_dir = cfg.default_output_dir or str(
                Path.home() / "Music" / "MusicaDL"
            )

        for url in urls:
            self.app.queue.add(url, profile)

    def _paste_urls(self):
        try:
            clip = self.clipboard_get()
            if clip:
                self.url_entry.delete(0, "end")
                self.url_entry.insert(0, clip.strip())
        except Exception:
            pass

    def refresh_profiles(self, preferred: str | None = None):
        """Recarga las opciones del menu manteniendo una seleccion valida."""
        names = self.app.profile_store.list_names()
        if not names:
            return
        current = self.profile_menu.get()
        try:
            self.profile_menu.configure(values=names)
        except Exception:
            return
        default = self.app.config_store.get().default_profile
        if preferred in names:
            chosen = preferred
        elif current in names:
            chosen = current
        elif default in names:
            chosen = default
        else:
            chosen = names[0]
        try:
            self.profile_menu.set(chosen)
        except Exception:
            pass

    def _clear_finished(self):
        for tid, w in list(self.task_widgets.items()):
            task = self.app.queue.tasks.get(tid)
            if task and task.status in (Status.DONE, Status.ERROR, Status.CANCELLED):
                self.selected.discard(tid)
                self._delete_thumb_cache(tid)
                w["frame"].destroy()
                del self.task_widgets[tid]
        self.app.queue.clear_finished()
        self._update_count()

    # -------------------------------------------------------------- eventos
    def _on_task_update(self, task: Task):
        self.after(0, lambda: self._apply_task_update(task))

    def _sync_existing(self):
        for task in list(self.app.queue.tasks.values()):
            self._apply_task_update(task)

    def _apply_task_update(self, task: Task):
        if task.id not in self.app.queue.tasks:
            return
        if task.id not in self.task_widgets:
            self._create_task_widget(task)
        self._update_task_widget(task)
        if task.thumbnail_url:
            self._ensure_thumbnail(task)
        self._update_count()

    # ------------------------------------------------------------ seleccion
    def _bind_select(self, widget, task_id: str):
        try:
            widget.bind(
                "<Button-1>",
                lambda event, tid=task_id: self._toggle_selection(tid),
            )
        except Exception:
            pass

    def _toggle_selection(self, task_id: str):
        if task_id in self.selected:
            self.selected.discard(task_id)
        else:
            self.selected.add(task_id)
        self._refresh_selection_visual(task_id)

    def _refresh_selection_visual(self, task_id: str):
        w = self.task_widgets.get(task_id)
        if not w:
            return
        selected = task_id in self.selected
        try:
            w["frame"].configure(
                fg_color=COLORS["surface2"] if selected else COLORS["surface"]
            )
            w["title"].configure(
                text_color=COLORS["primary"] if selected else COLORS["text"]
            )
        except Exception:
            pass

    def _clear_selection(self):
        for task_id in list(self.selected):
            self.selected.discard(task_id)
            self._refresh_selection_visual(task_id)

    # ---------------------------------------------------------------- tarjetas
    def _create_task_widget(self, task: Task):
        card = ctk.CTkFrame(self.task_list, fg_color=COLORS["surface"], corner_radius=12)
        card.pack(fill="x", pady=6, padx=2)

        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=12)

        thumb = ctk.CTkLabel(
            row, text="\u266a", width=80, height=80,
            fg_color=COLORS["surface2"], corner_radius=8,
            font=("Segoe UI", 32), text_color=COLORS["text_dim"],
        )
        thumb.pack(side="left", padx=(0, 14))

        body = ctk.CTkFrame(row, fg_color="transparent")
        body.pack(side="left", fill="both", expand=True)

        top = ctk.CTkFrame(body, fg_color="transparent")
        top.pack(fill="x", pady=(0, 4))

        title = ctk.CTkLabel(top, text=task.title or task.url, font=FONT_BOLD,
                             text_color=COLORS["text"], anchor="w")
        title.pack(side="left", fill="x", expand=True)

        cancel_btn = ctk.CTkButton(
            top, text="X", width=36, height=30,
            fg_color="transparent", hover_color=COLORS["danger"],
            text_color=COLORS["text_dim"], font=FONT,
            command=lambda: self.app.queue.cancel(task.id),
        )
        cancel_btn.pack(side="right")

        folder_btn = ctk.CTkButton(
            top, text="Carpeta", width=90, height=30,
            fg_color="transparent", hover_color=COLORS["surface2"],
            text_color=COLORS["text_dim"], font=FONT_SMALL,
            command=lambda t=task: self._open_folder(t),
        )

        retry_btn = ctk.CTkButton(
            top, text="Reintentar", width=100, height=30,
            fg_color="transparent", hover_color=COLORS["surface2"],
            text_color=COLORS["primary"], font=FONT_SMALL,
            command=lambda tid=task.id: self.app.queue.retry(tid),
        )

        detail_btn = ctk.CTkButton(
            top, text="Detalle", width=90, height=30,
            fg_color="transparent", hover_color=COLORS["surface2"],
            text_color=COLORS["text_dim"], font=FONT_SMALL,
            command=lambda t=task: self._show_details(t),
        )

        bar = ctk.CTkProgressBar(
            body, fg_color=COLORS["surface2"],
            progress_color=COLORS["primary"], height=7,
        )
        bar.pack(fill="x", pady=(0, 4))
        bar.set(0)

        bottom = ctk.CTkFrame(body, fg_color="transparent")
        bottom.pack(fill="x")

        status = ctk.CTkLabel(bottom, text=task.status.value,
                              font=FONT_SMALL, text_color=COLORS["text_dim"])
        status.pack(side="left")

        info = ctk.CTkLabel(bottom, text="", font=FONT_SMALL,
                            text_color=COLORS["text_dim"])
        info.pack(side="right")

        self.task_widgets[task.id] = {
            "frame": card, "row": row, "thumb": thumb, "title": title,
            "bar": bar, "status": status, "info": info,
            "cancel": cancel_btn, "folder": folder_btn, "retry": retry_btn,
            "detail": detail_btn, "thumb_image": None,
        }

        for widget in (card, row, thumb, body, top, title, bar, bottom,
                       status, info):
            self._bind_select(widget, task.id)

        if task.id in self.selected:
            self._refresh_selection_visual(task.id)

    def _update_task_widget(self, task: Task):
        w = self.task_widgets.get(task.id)
        if not w:
            return
        w["title"].configure(text=task.title or task.url)
        w["bar"].set(max(0, min(1, task.progress / 100.0)))
        w["status"].configure(text=task.status.value)

        if task.status == Status.DOWNLOADING:
            det = f"{task.progress:.1f}%"
            if task.speed:
                det += f" - {task.speed}"
            if task.eta:
                det += f" - ETA {task.eta}"
            w["info"].configure(text=det, text_color=COLORS["text"])
            w["bar"].configure(progress_color=COLORS["primary"])
            w["status"].configure(text_color=COLORS["primary"])
        elif task.status == Status.PROCESSING:
            w["info"].configure(text="convirtiendo...", text_color=COLORS["warning"])
            w["bar"].configure(progress_color=COLORS["warning"])
            w["status"].configure(text_color=COLORS["warning"])
        elif task.status == Status.DONE:
            w["info"].configure(text="completado", text_color=COLORS["success"])
            w["bar"].configure(progress_color=COLORS["success"])
            w["status"].configure(text_color=COLORS["success"])
        elif task.status == Status.ERROR:
            w["info"].configure(text=f"error: {task.error[:60]}", text_color=COLORS["danger"])
            w["bar"].configure(progress_color=COLORS["danger"])
            w["status"].configure(text_color=COLORS["danger"])
        elif task.status == Status.CANCELLED:
            w["info"].configure(text="cancelado", text_color=COLORS["text_dim"])
            w["bar"].configure(progress_color=COLORS["text_dim"])
        elif task.status == Status.QUEUED:
            w["info"].configure(text="en espera", text_color=COLORS["text_dim"])
            w["bar"].configure(progress_color=COLORS["primary"])
            w["status"].configure(text_color=COLORS["text_dim"])

        self._update_actions(w, task)

    def _update_actions(self, w: dict, task: Task):
        """Muestra solo los botones utiles para el estado de la tarea."""
        for key in ("cancel", "folder", "retry", "detail"):
            try:
                w[key].pack_forget()
            except Exception:
                pass

        if task.status in (Status.QUEUED, Status.DOWNLOADING, Status.PROCESSING):
            w["cancel"].configure(
                text="X", width=36,
                hover_color=COLORS["danger"], text_color=COLORS["text_dim"],
                command=lambda: self.app.queue.cancel(task.id),
            )
            w["cancel"].pack(side="right")
        elif task.status == Status.DONE:
            w["cancel"].configure(
                text="Abrir", width=70,
                hover_color=COLORS["surface2"], text_color=COLORS["primary"],
                command=lambda: self._open_file(task.output_path),
            )
            w["cancel"].pack(side="right")
            w["folder"].pack(side="right", padx=(0, 4))
        else:  # ERROR o CANCELLED
            w["retry"].configure(
                command=lambda: self.app.queue.retry(task.id)
            )
            w["retry"].pack(side="right")
            if task.status == Status.ERROR and task.details:
                w["detail"].pack(side="right", padx=(0, 4))

    def _show_details(self, task: Task):
        show_details(
            self, "Detalle de la descarga fallida",
            task.details or task.error or "(sin detalle)",
        )

    # ------------------------------------------------------------- miniaturas
    def _thumb_path(self, task_id: str) -> Path:
        return cache_dir() / f"{task_id}.jpg"

    def _delete_thumb_cache(self, task_id: str):
        self._thumb_loading.discard(task_id)
        self._thumb_loaded.discard(task_id)
        self._thumb_failed.discard(task_id)
        try:
            self._thumb_path(task_id).unlink(missing_ok=True)
        except Exception:
            pass

    def _ensure_thumbnail(self, task: Task):
        if not task.thumbnail_url:
            return
        if task.id in self._thumb_loaded or task.id in self._thumb_loading:
            return
        if task.id in self._thumb_failed:
            return
        if task.id not in self.task_widgets:
            return

        path = self._thumb_path(task.id)
        if path.exists():
            self._apply_thumbnail(task.id, path)
            return

        self._thumb_loading.add(task.id)
        proxy = task.profile.proxy if task.profile else ""
        threading.Thread(
            target=self._download_thumbnail,
            args=(task.id, task.thumbnail_url, path, proxy),
            daemon=True,
        ).start()

    def _download_thumbnail(self, task_id: str, url: str, path: Path,
                            proxy: str = ""):
        try:
            import requests
            kwargs = {
                "timeout": 15,
                "headers": {
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
                },
            }
            if proxy:
                kwargs["proxies"] = {"http": proxy, "https": proxy}
            response = requests.get(url, **kwargs)
            response.raise_for_status()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(response.content)
        except Exception:
            self._thumb_loading.discard(task_id)
            self._thumb_failed.add(task_id)
            try:
                path.unlink(missing_ok=True)
            except Exception:
                pass
            return

        self._thumb_loading.discard(task_id)
        try:
            if self.winfo_exists():
                self.after(0, lambda: self._apply_thumbnail(task_id, path))
        except Exception:
            pass

    def _apply_thumbnail(self, task_id: str, path: Path):
        if task_id in self._thumb_loaded or task_id in self._thumb_failed:
            return
        w = self.task_widgets.get(task_id)
        if not w or not self.winfo_exists():
            return
        try:
            from PIL import Image, ImageDraw, ImageOps

            with Image.open(path) as source:
                image = source.convert("RGBA")
            image = ImageOps.fit(image, (80, 80))
            mask = Image.new("L", (80, 80), 0)
            ImageDraw.Draw(mask).rounded_rectangle(
                (0, 0, 79, 79), radius=6, fill=255
            )
            image.putalpha(mask)

            ctk_image = ctk.CTkImage(
                light_image=image, dark_image=image, size=(80, 80)
            )
            w["thumb"].configure(image=ctk_image, text="")
            w["thumb_image"] = ctk_image
            self._thumb_loaded.add(task_id)
        except Exception:
            # Si falla, se mantiene el placeholder con el icono de musica.
            self._thumb_failed.add(task_id)
            try:
                path.unlink(missing_ok=True)
            except Exception:
                pass

    # ---------------------------------------------------------------- varios
    def _open_file(self, path: str):
        if path and os.path.isfile(path):
            try:
                os.startfile(path)
                return
            except Exception:
                pass
        if path and os.path.isdir(os.path.dirname(path)):
            try:
                os.startfile(os.path.dirname(path))
                return
            except Exception:
                pass
        show_error(
            self, "Archivo no encontrado",
            "El archivo ya no esta en su ubicacion original. Puede que lo "
            "hayas movido o eliminado.",
        )

    def _open_folder(self, task: Task):
        folder = ""
        if task.output_path:
            folder = os.path.dirname(task.output_path)
        if not folder and task.profile is not None:
            folder = task.profile.output_dir or ""
        if folder and os.path.isdir(folder):
            try:
                os.startfile(folder)
                return
            except Exception:
                pass
        show_error(
            self, "Carpeta no encontrada",
            "No se encontro la carpeta de destino de esta descarga.",
        )

    def _update_count(self):
        n = len(self.app.queue.tasks)
        self.count_label.configure(text=f"{n} tarea{'s' if n != 1 else ''}")
