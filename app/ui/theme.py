"""Tema visual: tinta cálida, cobre y salvia."""

from pathlib import Path

# Tema JSON para los widgets nativos de customtkinter (menús, checks, scrollbars).
THEME_PATH = Path(__file__).with_name("theme.json")

COLORS = {
    # Fondos neutros con un leve matiz cálido, nada de azul-violeta sintético.
    "bg":         "#14161a",
    "surface":    "#1d2026",
    "surface2":   "#282c34",
    "border":     "#383d47",
    # Cobre como acento principal.
    "primary":    "#c98a5e",
    "primary_h":  "#d9a077",
    "on_primary": "#1b1410",
    # Verdes y ámbar apagados, tipo pigmento.
    "success":    "#86a97b",
    "warning":    "#d6a34a",
    "danger":     "#cf6f5f",
    "danger_h":   "#b85a4b",
    # Blancos y grises cálidos.
    "text":       "#efe8dd",
    "text_dim":   "#9b958b",
}

# Escala tipográfica generosa y legible.
FONT = ("Segoe UI", 13)
FONT_SMALL = ("Segoe UI", 11)
FONT_BOLD = ("Segoe UI", 13, "bold")
FONT_SECTION = ("Segoe UI", 15, "bold")
FONT_TITLE = ("Segoe UI", 22, "bold")
FONT_BIG = ("Segoe UI", 26, "bold")
FONT_HEADER = ("Segoe UI", 24, "bold")
