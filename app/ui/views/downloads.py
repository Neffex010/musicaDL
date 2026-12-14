"""Vista principal de descargas."""
from __future__ import annotations

import os
import re
import threading
import time
import customtkinter as ctk
from copy import deepcopy
from pathlib import Path
from queue import Empty, SimpleQueue
from urllib.parse import urlparse

from app.ui.theme import (
    COLORS, FONT, FONT_SMALL, FONT_BOLD, FONT_HEADER,
    FONT_SUBTITLE, FONT_PILL,
)
from app.core.queue import Task, Status
from app.ui.widgets.dialogs import show_details, show_error, show_info
from app.utils.paths import cache_dir


def _is_web_url(value: str) -> bool:
    """True si el texto parece un enlace http(s) con destino."""
    try:
        parsed = urlparse((value or "").strip())
    except Exception:
        return False
    return parsed.scheme.lower() in ("http", "https") and bool(parsed.netloc)


def _normalize_url(value: str) -> str:
    """Devuelve la URL lista para encolar, o ``""`` si no es valida.

    Acepta ``youtube.com/watch?v=...`` y le anade el esquema, que es lo que
    suele pegar el usuario desde la barra del navegador.
    """
    text = (value or "").strip()
    if not text:
        return ""
    if "://" not in text and re.match(
        r"^[\w.-]+\.[a-z]{2,}(?:[/?#]|$)", text, re.IGNORECASE
    ):
        text = "https://" + text
    return text if _is_web_url(text) else ""


class DownloadsView(ctk.CTkFrame):
    def __init__(self, parent, app):
        super().__init__(parent, fg_color=COLORS["bg"])
        self.app = app
        self.task_widgets: dict[str, dict] = {}
        self.selected: set[str] = set()
        self._thumb_loading: set[str] = set()
        self._thumb_loaded: set[str] = set()
        self._thumb_failed: set[str] = set()
        self._reorder_pending = False
        # Cola segura entre hilos para no crear cientos de tarjetas de golpe.
        self._incoming: SimpleQueue[Task] = SimpleQueue()
        self._drain_scheduled = False
        self._search_job = None
        self._build()
        self._bind_hotkeys()
        self.app.queue.subscribe(self._on_task_update)
        self.after(50, self._sync_existing)

    def _build(self):
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", pady=(0, 16))
        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.pack(side="left")
        ctk.CTkLabel(title_box, text="Descargas",
                     font=FONT_HEADER,
                     text_color=COLORS["text"]).pack(anchor="w")
        ctk.CTkLabel(title_box, text="Pega un enlace, elige el perfil y listo.",
                     font=FONT_SUBTITLE,
                     text_color=COLORS["text_dim"]).pack(anchor="w", pady=(2, 0))
        self.count_label = ctk.CTkLabel(
            header, text="0 tareas", font=FONT_PILL,
            text_color=COLORS["text_dim"], fg_color=COLORS["surface2"],
            corner_radius=20,
        )
        self.count_label.pack(side="right", ipadx=12, ipady=5)

        bar = ctk.CTkFrame(self, fg_color=COLORS["surface"], corner_radius=14,
                           border_width=1, border_color=COLORS["border_soft"])
        bar.pack(fill="x", pady=(0, 14))

        self.url_entry = ctk.CTkEntry(
            bar, placeholder_text="Pega una URL aquí...",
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
            bar, text="Añadir", width=120, height=46,
            fg_color=COLORS["primary"], hover_color=COLORS["primary_h"],
            text_color=COLORS["on_primary"],
            font=FONT_BOLD, command=self._add_urls,
        ).pack(side="left", padx=(0, 8), pady=12)

        ctk.CTkButton(
            bar, text="Pegar", width=90, height=46,
            fg_color=COLORS["surface2"], hover_color=COLORS["border"],
            font=FONT, command=self._paste_urls,
        ).pack(side="left", padx=(0, 14), pady=12)

        filters = ctk.CTkFrame(self, fg_color="transparent")
        filters.pack(fill="x", pady=(0, 8))

        self.search_entry = ctk.CTkEntry(
            filters,
            placeholder_text="Buscar por título o URL...",
            height=38, font=FONT,
        )
        self.search_entry.pack(side="left", fill="x", expand=True)
        self.search_entry.bind(
            "<KeyRelease>", lambda _e: self._schedule_search())

        self.filter_menu = ctk.CTkOptionMenu(
            filters,
            values=["Todas", "En curso", "En pausa", "Completadas",
                    "Errores", "Canceladas"],
            width=150, height=38, font=FONT, dynamic_resizing=False,
            command=lambda _v: self._schedule_reorder(),
        )
        self.filter_menu.set("Todas")
        self.filter_menu.pack(side="left", padx=(8, 0))

        self.order_menu = ctk.CTkOptionMenu(
            filters, values=["Orden de la cola", "Recientes primero",
                             "Antiguas primero"],
            width=190, height=38, font=FONT, dynamic_resizing=False,
            command=lambda _v: self._schedule_reorder(),
        )
        self.order_menu.set("Orden de la cola")
        self.order_menu.pack(side="left", padx=(8, 0))

        tools = ctk.CTkFrame(self, fg_color="transparent")
        tools.pack(fill="x", pady=(0, 10))
        ctk.CTkButton(
            tools, text="Subir", width=80, height=34,
            fg_color=COLORS["surface2"], hover_color=COLORS["surface3"],
            text_color=COLORS["text_dim"],
            font=FONT_SMALL, command=lambda: self._move_selected(-1),
        ).pack(side="left")
        ctk.CTkButton(
            tools, text="Bajar", width=80, height=34,
            fg_color=COLORS["surface2"], hover_color=COLORS["surface3"],
            text_color=COLORS["text_dim"],
            font=FONT_SMALL, command=lambda: self._move_selected(1),
        ).pack(side="left", padx=(6, 0))
        ctk.CTkButton(
            tools, text="Limpiar terminadas", width=170, height=34,
            fg_color="transparent", hover_color=COLORS["surface2"],
            text_color=COLORS["text_dim"],
            font=FONT_SMALL, command=self._clear_finished,
        ).pack(side="left", padx=(6, 0))

        self.task_list = ctk.CTkScrollableFrame(
            self, fg_color=COLORS["bg"], corner_radius=0,
        )
        self.task_list.pack(fill="both", expand=True)

        self.empty_state = ctk.CTkFrame(
            self.task_list, fg_color=COLORS["surface"], corner_radius=16,
            border_width=1, border_color=COLORS["border_soft"],
        )
        ctk.CTkLabel(
            self.empty_state, text="♪", font=("Segoe UI", 40),
            text_color=COLORS["primary"],
        ).pack(pady=(30, 4))
        self.empty_title = ctk.CTkLabel(
            self.empty_state, text="Aún no hay descargas",
            font=FONT_BOLD, text_color=COLORS["text"],
        )
        self.empty_title.pack()
        self.empty_sub = ctk.CTkLabel(
            self.empty_state,
            text="Pega una URL arriba y pulsa Añadir para empezar.",
            font=FONT, text_color=COLORS["text_dim"],
        )
        self.empty_sub.pack(pady=(4, 30))
        self.empty_state.pack(fill="x", pady=20, padx=2)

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
            ("<space>", self._on_space),
            ("<Control-f>", self._on_ctrl_f),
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
                             "<Control-KP_Enter>", "<Delete>", "<Control-l>",
                             "<space>", "<Control-f>"):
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

    def _typing(self) -> bool:
        """True si el foco esta en un campo de texto (URL o busqueda)."""
        return self._focus_in(self.url_entry) or self._focus_in(self.search_entry)

    def _on_space(self, event=None):
        if not self._hotkeys_active(event) or self._typing():
            return None
        if not self.selected:
            return None
        for task_id in list(self.selected):
            self.app.queue.toggle_pause(task_id)
        return "break"

    def _on_ctrl_f(self, event=None):
        if not self._hotkeys_active(event):
            return None
        try:
            self.search_entry.focus_set()
        except Exception:
            pass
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
                "en la lista antes de añadir descargas.",
            )
            self.refresh_profiles()
            return

        if not profile.output_dir:
            profile = deepcopy(profile)
            cfg = self.app.config_store.get()
            profile.output_dir = cfg.default_output_dir or str(
                Path.home() / "Music" / "MusicaDL"
            )

        valid: list[str] = []
        invalid: list[str] = []
        duplicates: list[str] = []
        seen: set[str] = set()
        for raw in urls:
            url = _normalize_url(raw)
            if not url:
                invalid.append(raw)
                continue
            if url in seen or self.app.queue.find_active(url) is not None:
                duplicates.append(url)
                continue
            seen.add(url)
            valid.append(url)

        for url in valid:
            self.app.queue.add(url, profile)

        if invalid or duplicates:
            parts = []
            if valid:
                parts.append(f"Se añadieron {len(valid)} descarga(s).")
            if duplicates:
                parts.append(
                    "Ya estaban en la cola:\n" + "\n".join(duplicates[:5])
                )
            if invalid:
                parts.append(
                    "Enlaces no válidos:\n" + "\n".join(invalid[:5])
                )
            show_info(self, "Añadir descargas", "\n\n".join(parts))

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
        self._schedule_reorder()

    # -------------------------------------------------------------- eventos
    def _on_task_update(self, task: Task):
        self._incoming.put(task)
        if self._drain_scheduled:
            return
        self._drain_scheduled = True
        try:
            self.after(0, self._drain_updates)
        except Exception:
            self._drain_scheduled = False

    def _drain_updates(self):
        self._drain_scheduled = False
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        for _ in range(40):
            try:
                task = self._incoming.get_nowait()
            except Empty:
                break
            self._apply_task_update(task)
        if not self._incoming.empty():
            self._drain_scheduled = True
            self.after(1, self._drain_updates)

    def _sync_existing(self):
        for task in list(self.app.queue.tasks.values()):
            self._on_task_update(task)

    def _apply_task_update(self, task: Task):
        if task.id not in self.app.queue.tasks:
            return
        widget = self.task_widgets.get(task.id)
        created = widget is None
        previous = widget.get("status_value") if widget else None
        previous_title = widget.get("title_value") if widget else None
        if created:
            self._create_task_widget(task)
        self._update_task_widget(task)
        if task.thumbnail_url:
            self._ensure_thumbnail(task)
        widget = self.task_widgets.get(task.id)
        if widget is not None:
            widget["status_value"] = task.status
            widget["title_value"] = task.title
        if created or previous != task.status or previous_title != task.title:
            self._schedule_reorder()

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
                fg_color=COLORS["surface2"] if selected else COLORS["surface"],
                border_color=(COLORS["primary"] if selected
                              else COLORS["border_soft"]),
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
        card = ctk.CTkFrame(
            self.task_list, fg_color=COLORS["surface"], corner_radius=14,
            border_width=1, border_color=COLORS["border_soft"],
        )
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
            top, text="Cancelar", width=96, height=30,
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

        pause_btn = ctk.CTkButton(
            top, text="Pausar", width=90, height=30,
            fg_color="transparent", hover_color=COLORS["surface2"],
            text_color=COLORS["text_dim"], font=FONT_SMALL,
            command=lambda tid=task.id: self._toggle_pause(tid),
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

        dot = ctk.CTkLabel(bottom, text="●", width=12,
                           font=("Segoe UI", 9),
                           text_color=COLORS["text_faint"])
        dot.pack(side="left", padx=(0, 6))

        status = ctk.CTkLabel(bottom, text=task.status.value,
                              font=FONT_SMALL, text_color=COLORS["text_dim"])
        status.pack(side="left")

        info = ctk.CTkLabel(bottom, text="", font=FONT_SMALL,
                            text_color=COLORS["text_dim"])
        info.pack(side="right")

        self.task_widgets[task.id] = {
            "frame": card, "row": row, "thumb": thumb, "title": title,
            "bar": bar, "status": status, "info": info, "dot": dot,
            "cancel": cancel_btn, "folder": folder_btn, "retry": retry_btn,
            "pause": pause_btn, "detail": detail_btn, "thumb_image": None,
            "status_value": task.status, "title_value": task.title,
        }

        for widget in (card, row, thumb, body, top, title, bar, bottom,
                       dot, status, info):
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
                det += f"  ·  {task.speed}"
            if task.eta:
                det += f"  ·  ETA {task.eta}"
            w["info"].configure(text=det, text_color=COLORS["text"])
            w["bar"].configure(progress_color=COLORS["primary"])
            w["status"].configure(text_color=COLORS["primary"])
        elif task.status == Status.PROCESSING:
            w["info"].configure(text="convirtiendo...", text_color=COLORS["warning"])
            w["bar"].configure(progress_color=COLORS["warning"])
            w["status"].configure(text_color=COLORS["warning"])
        elif task.status == Status.DONE:
            done = Path(task.output_path).name if task.output_path else "listo"
            w["info"].configure(text=done, text_color=COLORS["success"])
            w["bar"].configure(progress_color=COLORS["success"])
            w["status"].configure(text_color=COLORS["success"])
        elif task.status == Status.ERROR:
            w["info"].configure(text=task.error[:70],
                                text_color=COLORS["danger"])
            w["bar"].configure(progress_color=COLORS["danger"])
            w["status"].configure(text_color=COLORS["danger"])
        elif task.status == Status.PAUSED:
            detail = f"{task.progress:.1f}% en pausa"
            w["info"].configure(text=detail, text_color=COLORS["warning"])
            w["bar"].configure(progress_color=COLORS["warning"])
            w["status"].configure(text_color=COLORS["warning"])
        elif task.status == Status.RETRYING:
            attempts = getattr(task, "attempts", 0)
            total = getattr(self.app.queue, "retry_attempts", 0)
            delay = getattr(self.app.queue, "retry_delay", 0)
            detail = f"error temporal: reintento {attempts} de {total}"
            if delay:
                detail += f" en {delay} s"
            w["info"].configure(text=detail, text_color=COLORS["warning"])
            w["bar"].configure(progress_color=COLORS["warning"])
            w["status"].configure(text_color=COLORS["warning"])
        elif task.status == Status.CANCELLED:
            w["info"].configure(text="", text_color=COLORS["text_dim"])
            w["bar"].configure(progress_color=COLORS["text_dim"])
        elif task.status == Status.QUEUED:
            w["info"].configure(text="", text_color=COLORS["text_dim"])
            w["bar"].configure(progress_color=COLORS["primary"])
            w["status"].configure(text_color=COLORS["text_dim"])

        dot_colors = {
            Status.DOWNLOADING: COLORS["primary"],
            Status.PROCESSING: COLORS["warning"],
            Status.RETRYING: COLORS["warning"],
            Status.PAUSED: COLORS["warning"],
            Status.DONE: COLORS["success"],
            Status.ERROR: COLORS["danger"],
            Status.CANCELLED: COLORS["text_faint"],
            Status.QUEUED: COLORS["text_dim"],
        }
        w["dot"].configure(
            text_color=dot_colors.get(task.status, COLORS["text_faint"])
        )

        self._update_actions(w, task)

    def _update_actions(self, w: dict, task: Task):
        """Muestra solo los botones utiles para el estado de la tarea."""
        for key in ("cancel", "folder", "retry", "detail", "pause"):
            try:
                w[key].pack_forget()
            except Exception:
                pass

        if task.status in (Status.QUEUED, Status.DOWNLOADING,
                           Status.PROCESSING):
            w["cancel"].configure(
                text="Cancelar", width=96,
                hover_color=COLORS["danger"], text_color=COLORS["text_dim"],
                command=lambda: self.app.queue.cancel(task.id),
            )
            w["cancel"].pack(side="right")
            w["pause"].configure(
                text="Pausar", width=90,
                hover_color=COLORS["surface2"], text_color=COLORS["text_dim"],
                command=lambda: self._toggle_pause(task.id),
            )
            w["pause"].pack(side="right", padx=(0, 4))
        elif task.status == Status.PAUSED:
            w["cancel"].configure(
                text="Cancelar", width=96,
                hover_color=COLORS["danger"], text_color=COLORS["text_dim"],
                command=lambda: self.app.queue.cancel(task.id),
            )
            w["cancel"].pack(side="right")
            w["pause"].configure(
                text="Reanudar", width=100,
                hover_color=COLORS["surface2"], text_color=COLORS["primary"],
                command=lambda: self._toggle_pause(task.id),
            )
            w["pause"].pack(side="right", padx=(0, 4))
        elif task.status == Status.RETRYING:
            w["cancel"].configure(
                text="Cancelar", width=96,
                hover_color=COLORS["danger"], text_color=COLORS["text_dim"],
                command=lambda: self.app.queue.cancel(task.id),
            )
            w["cancel"].pack(side="right")
            w["retry"].configure(
                text="Ahora", width=80,
                command=lambda: self.app.queue.retry_now(task.id),
            )
            w["retry"].pack(side="right", padx=(0, 4))
            w["pause"].configure(
                text="Pausar", width=90,
                hover_color=COLORS["surface2"], text_color=COLORS["text_dim"],
                command=lambda: self._toggle_pause(task.id),
            )
            w["pause"].pack(side="right", padx=(0, 4))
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

    def _toggle_pause(self, task_id: str):
        self.app.queue.toggle_pause(task_id)

    def _move_selected(self, direction: int):
        """Mueve las tareas seleccionadas dentro de la cola de espera."""
        pending = self.app.queue.pending_ids()
        selected = [tid for tid in pending if tid in self.selected]
        if not selected:
            return
        if direction < 0:
            for task_id in selected:
                self.app.queue.move(task_id, -1)
        else:
            for task_id in reversed(selected):
                self.app.queue.move(task_id, 1)
        self._schedule_reorder()

    # -------------------------------------------------------- busqueda/filtros
    def _matches(self, task: Task) -> bool:
        query = self.search_entry.get().strip().lower()
        if query:
            haystack = f"{task.title}\n{task.url}".lower()
            if query not in haystack:
                return False
        mode = self.filter_menu.get()
        if mode == "En curso":
            return task.status in (Status.QUEUED, Status.DOWNLOADING,
                                   Status.PROCESSING, Status.RETRYING)
        if mode == "En pausa":
            return task.status == Status.PAUSED
        if mode == "Completadas":
            return task.status == Status.DONE
        if mode == "Errores":
            return task.status == Status.ERROR
        if mode == "Canceladas":
            return task.status == Status.CANCELLED
        return True

    def _schedule_search(self):
        """Espera a que el usuario deje de escribir antes de filtrar."""
        if self._search_job is not None:
            try:
                self.after_cancel(self._search_job)
            except Exception:
                pass
        try:
            self._search_job = self.after(120, self._schedule_reorder)
        except Exception:
            self._search_job = None

    def _schedule_reorder(self):
        """Reordena como mucho una vez por ciclo del bucle de eventos."""
        if self._reorder_pending:
            return
        self._reorder_pending = True
        try:
            self.after_idle(self._do_reorder)
        except Exception:
            self._reorder_pending = False

    def _do_reorder(self):
        self._reorder_pending = False
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return

        tasks = self._ordered_tasks()
        visible = 0
        for task in tasks:
            widget = self.task_widgets.get(task.id)
            if widget is None:
                continue
            try:
                widget["frame"].pack_forget()
                if self._matches(task):
                    widget["frame"].pack(fill="x", pady=6, padx=2)
                    visible += 1
            except Exception:
                continue
        self._sync_empty_state(visible, len(tasks))
        self._update_count()

    def _sync_empty_state(self, visible: int, total: int):
        """Muestra la tarjeta de bienvenida solo si no hay nada que listar."""
        try:
            if visible:
                self.empty_state.pack_forget()
                return
            if total:
                self.empty_title.configure(text="Sin resultados")
                self.empty_sub.configure(
                    text="Prueba con otra búsqueda o cambia el filtro."
                )
            else:
                self.empty_title.configure(text="Aún no hay descargas")
                self.empty_sub.configure(
                    text="Pega una URL arriba y pulsa Añadir para empezar."
                )
            self.empty_state.pack(fill="x", pady=20, padx=2)
        except Exception:
            pass

    def _ordered_tasks(self) -> list[Task]:
        """Orden visible: activas, cola real, pausadas y terminadas."""
        tasks = list(self.app.queue.tasks.values())
        mode = self.order_menu.get()
        if mode != "Orden de la cola":
            reverse = mode == "Recientes primero"
            return sorted(tasks, key=lambda t: (t.created_at, t.id),
                          reverse=reverse)

        pending_index = {
            task_id: index
            for index, task_id in enumerate(self.app.queue.pending_ids())
        }

        def key(task: Task):
            if task.status in (Status.DOWNLOADING, Status.PROCESSING,
                               Status.RETRYING):
                return (0, task.created_at)
            if task.status == Status.QUEUED:
                return (1, pending_index.get(task.id, float("inf")))
            if task.status == Status.PAUSED:
                return (2, task.created_at)
            return (3, -task.created_at)

        return sorted(tasks, key=key)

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
        tasks = list(self.app.queue.tasks.values())
        total = len(tasks)
        shown = sum(1 for task in tasks if self._matches(task))
        if shown == total:
            text = f"{total} tarea{'s' if total != 1 else ''}"
        else:
            text = f"{shown} de {total} tareas"
        active = any(
            task.status in (Status.QUEUED, Status.DOWNLOADING,
                            Status.PROCESSING, Status.RETRYING)
            for task in tasks
        )
        self.count_label.configure(
            text=text,
            text_color=COLORS["primary"] if active else COLORS["text_dim"],
        )
