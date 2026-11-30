"""Estilo visual de GestIA: el de la landing (azul medianoche y cian óptico), claro y oscuro.

Colores de marca: azul medianoche ``#060913``, superficie ``#0d1324``, cian óptico ``#38bdf8``
y tinta ``#03101d`` para el texto sobre el cian. El modo claro usa la misma familia: fondos fríos
casi blancos y un cian más profundo (``#0ea5e9``). Todo color de la interfaz sale de una
``Palette``; nada fija colores por su cuenta, así el modo cambia la aplicación entera de una vez.

Contraste (WCAG 2.1 AA, 4,5:1 para texto): el cian se usa como relleno con texto en tinta encima
(más de 7:1). Como texto, en modo claro se usa ``accent_text`` (``#0369a1``), un tono más oscuro
de la misma familia (≥ 4,8:1 sobre los fondos claros).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

NAVY, SURFACE, CYAN, INK, WHITE = "#060913", "#0d1324", "#38bdf8", "#03101d", "#ffffff"
SKY = "#0ea5e9"  # cian del modo claro
# Qt solo admite rutas con «/» en las hojas de estilo, también en Windows.
CHECK_ICON = (Path(__file__).parent / "assets" / "check.svg").as_posix()
# Como la landing: geométrica para el texto y monoespaciada para etiquetas técnicas.
# Si Space Grotesk / JetBrains Mono no están instaladas, Windows usa Segoe UI y Cascadia Mono.
FONT_FAMILY = '"Space Grotesk", "Segoe UI Variable Display", "Segoe UI", "Inter", sans-serif'
MONO_FAMILY = '"JetBrains Mono", "Cascadia Mono", "Consolas", monospace'


@dataclass(frozen=True, slots=True)
class Palette:
    name: str
    background: str  # fondo de la ventana
    surface: str  # tarjetas
    surface_alt: str  # campos, botones secundarios
    text: str
    text_muted: str
    border: str
    accent: str
    accent_hover: str
    accent_soft: str  # fondo de chips y selección
    accent_text: str  # texto naranja legible sobre el fondo de esta paleta
    on_accent: str  # texto sobre el naranja
    preview: str  # fondo de la cámara y del puntero
    success: str
    warning: str
    danger: str
    info: str
    special: str


LIGHT = Palette(
    name="claro",
    background="#f4f7fb",
    surface=WHITE,
    surface_alt="#eef2f8",
    text="#0b1220",
    text_muted="#4a5568",
    border="#d6deea",
    accent=SKY,
    accent_hover="#38bdf8",
    accent_soft="#e0f2fe",
    accent_text="#0369a1",
    on_accent=INK,
    preview=NAVY,
    success="#047857",
    warning="#b45309",
    danger="#b91c1c",
    info="#1d4ed8",
    special="#4f46e5",
)

DARK = Palette(
    name="oscuro",
    background=NAVY,
    surface=SURFACE,
    surface_alt="#141c33",
    text="#e6edf7",
    text_muted="#8d99b0",
    border="#1f2840",
    accent=CYAN,
    accent_hover="#5cc8fa",
    accent_soft="#0c2a3f",
    accent_text=CYAN,
    on_accent=INK,
    preview="#03060e",
    success="#34d399",
    warning="#fbbf24",
    danger="#f87171",
    info="#93c5fd",
    special="#a5b4fc",
)

_current = LIGHT


def current() -> Palette:
    """Paleta en uso; los widgets que se dibujan a mano la consultan al pintarse."""
    return _current


def palette_for(dark: bool) -> Palette:
    return DARK if dark else LIGHT


@dataclass(slots=True)
class AppearanceSettings:
    dark_mode: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> AppearanceSettings:
        if not isinstance(raw, dict):
            raise ValueError("Ajustes de apariencia no válidos")
        settings = cls(**raw)
        if not isinstance(settings.dark_mode, bool):
            raise ValueError("El modo oscuro debe ser verdadero o falso")
        return settings


def stylesheet(p: Palette) -> str:
    """Hoja de estilo Qt con el lenguaje de la landing: superficies con borde fino, cian y mono."""
    return f"""
* {{ font-family: {FONT_FAMILY}; font-size: 13px; }}
QWidget {{ color: {p.text}; }}
QMainWindow, QDialog, QMessageBox, QInputDialog {{ background: {p.background}; }}
QToolTip {{ background: {p.surface}; color: {p.text}; border: 1px solid {p.border};
           padding: 6px 8px; border-radius: 8px; }}

QFrame#card {{ background: {p.surface}; border: 1px solid {p.border}; border-radius: 16px; }}
QFrame#header {{ background: {p.background}; border: none;
                 border-bottom: 1px solid {p.border}; }}
QLabel#brand {{ font-size: 20px; font-weight: 600; letter-spacing: -0.5px; }}
QLabel#eyebrow {{ color: {p.accent_text}; font-family: {MONO_FAMILY}; font-size: 11px;
                  font-weight: 600; letter-spacing: 1.5px; }}
QLabel#muted, QLabel#guidance {{ color: {p.text_muted}; }}
QLabel#preview {{ background: {p.preview}; color: #8d99b0; border: 1px solid {p.border};
                  border-radius: 12px; }}
QLabel#pill {{ background: transparent; color: {p.accent_text}; border: 1px solid {p.border};
               border-radius: 6px; padding: 3px 10px; font-family: {MONO_FAMILY};
               font-size: 11px; font-weight: 600; letter-spacing: 1.5px; }}

QPushButton {{ background: {p.surface_alt}; color: {p.text}; border: 1px solid {p.border};
               border-radius: 10px; padding: 7px 16px; font-weight: 600; }}
QPushButton:hover {{ border-color: {p.accent}; color: {p.accent_text}; }}
QPushButton:pressed {{ background: {p.accent_soft}; color: {p.accent_text};
                       border-color: {p.accent}; padding-top: 8px; padding-bottom: 6px; }}
QPushButton:checked {{ background: {p.accent_soft}; color: {p.accent_text};
                       border-color: {p.accent}; }}
QPushButton:disabled {{ color: {p.text_muted}; background: {p.surface_alt};
                        border-color: {p.border}; }}
QPushButton[primary="true"] {{ background: {p.accent}; color: {p.on_accent};
                               border-color: {p.accent}; }}
QPushButton[primary="true"]:hover {{ background: {p.accent_hover};
                                     border-color: {p.accent_hover}; color: {p.on_accent}; }}
QPushButton[primary="true"]:pressed {{ background: {p.accent}; color: {p.on_accent};
                                       padding-top: 8px; padding-bottom: 6px; }}
QPushButton[primary="true"]:disabled {{ background: {p.accent_soft}; color: {p.text_muted};
                                        border-color: {p.accent_soft}; }}

QComboBox, QSpinBox, QLineEdit {{ background: {p.surface_alt}; color: {p.text};
    border: 1px solid {p.border}; border-radius: 10px; padding: 5px 10px; min-height: 20px; }}
QComboBox:hover, QSpinBox:hover, QLineEdit:focus {{ border-color: {p.accent}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {p.surface}; color: {p.text};
    border: 1px solid {p.border}; selection-background-color: {p.accent_soft};
    selection-color: {p.text}; outline: none; }}
QSpinBox::up-button, QSpinBox::down-button {{ border: none; width: 16px; }}

QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 5px;
                        border: 1px solid {p.border}; background: {p.surface_alt}; }}
QCheckBox::indicator:hover {{ border-color: {p.accent}; }}
QCheckBox::indicator:checked {{ background: {p.accent}; border-color: {p.accent};
                                image: url({CHECK_ICON}); }}

QTabWidget::pane {{ border: none; top: 6px; }}
QTabBar::tab {{ background: transparent; color: {p.text_muted};
                border: 1px solid {p.border}; border-radius: 8px;
                padding: 6px 14px; margin-right: 6px; font-weight: 600; }}
QTabBar::tab:hover {{ color: {p.text}; border-color: {p.accent}; }}
QTabBar::tab:selected {{ background: {p.accent_soft}; color: {p.accent_text};
                         border-color: {p.accent}; }}

QTabBar QToolButton {{ background: {p.surface_alt}; border: 1px solid {p.border};
                       border-radius: 6px; margin: 2px; }}
QTabBar QToolButton:hover {{ border-color: {p.accent}; }}

QListWidget {{ background: {p.surface_alt}; border: 1px solid {p.border};
               border-radius: 10px; padding: 4px; }}
QListWidget::item {{ border-radius: 6px; padding: 4px 6px; }}
QListWidget::item:selected {{ background: {p.accent_soft}; color: {p.text};
                              border-left: 2px solid {p.accent}; }}

QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: {p.border}; }}
QSlider::sub-page:horizontal {{ background: {p.accent}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {p.surface}; border: 2px solid {p.accent};
                              width: 14px; height: 14px; margin: -7px 0; border-radius: 9px; }}
QSlider::handle:horizontal:disabled {{ border-color: {p.border}; }}
QSlider::sub-page:horizontal:disabled {{ background: {p.border}; }}

QProgressBar {{ background: {p.border}; border: none; border-radius: 2px; max-height: 6px; }}
QProgressBar::chunk {{ background: {p.accent}; border-radius: 2px; }}

QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: {p.border}; border-radius: 5px; min-height: 24px; }}
QScrollBar::handle:vertical:hover {{ background: {p.text_muted}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
"""


def keyboard_stylesheet(p: Palette) -> str:
    """Teclas del teclado virtual y del menú rápido con la misma paleta."""
    return f"""
QWidget {{ background: {p.background}; color: {p.text}; font-family: {FONT_FAMILY}; }}
QPushButton {{ background: {p.surface}; color: {p.text}; border: 1px solid {p.border};
               border-radius: 8px; font-weight: 600; padding: 2px; }}
QPushButton:hover {{ border-color: {p.accent}; color: {p.accent_text}; }}
QPushButton:pressed {{ background: {p.accent}; color: {p.on_accent}; }}
QPushButton[role="special"] {{ background: {p.surface_alt}; color: {p.text_muted}; }}
QPushButton[role="suggestion"] {{ background: {p.accent_soft}; color: {p.accent_text}; }}
QPushButton[role="active"] {{ background: {p.accent}; color: {p.on_accent};
                              border-color: {p.accent}; }}
QPushButton:disabled {{ color: {p.text_muted}; background: {p.surface_alt}; }}
"""


def apply(dark: bool) -> Palette:
    """Aplica el tema a toda la aplicación y lo deja como paleta actual."""
    global _current
    from PySide6.QtWidgets import QApplication

    _current = palette_for(dark)
    app = QApplication.instance()
    if app is not None:
        app.setStyleSheet(stylesheet(_current))
    return _current
