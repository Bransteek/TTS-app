"""Tema de la app: negro y morado, en un solo sitio.

`apply_theme(app)` pone el estilo Fusion, una paleta oscura (para que los diálogos
estándar y los menús también salgan oscuros) y una hoja de estilo QSS. Los widgets no
llevan estilos propios: se marcan con un nombre de objeto o una propiedad dinámica y
aquí se decide su aspecto:

- `role="primary"`: botón de la acción principal (morado relleno), p. ej. «Leer».
- `role="danger"`: botón que borra algo (borde rojo suave).
- `role="error"`: etiqueta de error en línea.
- `role="secondary"`: texto de apoyo (gris lavanda).
- `objectName "badge"`: píldora morada («Traducido del inglés»).
- `objectName "notice"` con `level` info/warn/error: aviso de la ventana.
- `objectName "sentence"` con `highlight` true/false: la frase que se lee.
- `objectName "docTitle"`: título del documento que se lee.

Tras cambiar una propiedad dinámica en vivo hay que llamar a `repolish(widget)`.
"""
from __future__ import annotations

import logging
import tempfile
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QStyleFactory, QWidget

log = logging.getLogger(__name__)

# --- fichas de color -------------------------------------------------------------------

BG = "#0E0B14"  # fondo de la ventana
SURFACE = "#17131F"  # campos, tablas, paneles
RAISED = "#221B2E"  # botones, encima de la superficie / al pasar el ratón
RAISED_HOVER = "#2B2240"
BORDER = "#2E2540"  # bordes sutiles teñidos de morado
BORDER_STRONG = "#4A3B6B"

ACCENT = "#8B5CF6"  # morado principal
ACCENT_HOVER = "#A78BFA"  # al pasar el ratón y enlaces
ACCENT_PRESSED = "#6D28D9"
ACCENT_SOFT = "#2A1F45"  # selección y fondos teñidos

TEXT = "#ECE8F5"  # texto principal
TEXT_MUTED = "#A79FB8"  # texto secundario
TEXT_DISABLED = "#5E5670"
ON_ACCENT = "#FFFFFF"

WARN = "#F5B95C"  # ámbar suave
WARN_BG = "#2A2114"
ERROR = "#FF8A8A"  # rojo suave
ERROR_BG = "#2C1519"

RADIUS = 8


def build_palette() -> QPalette:
    """Paleta oscura: la heredan los diálogos estándar, los menús y lo que no toca la QSS."""
    p = QPalette()
    roles = {
        QPalette.ColorRole.Window: BG,
        QPalette.ColorRole.WindowText: TEXT,
        QPalette.ColorRole.Base: SURFACE,
        QPalette.ColorRole.AlternateBase: RAISED,
        QPalette.ColorRole.ToolTipBase: SURFACE,
        QPalette.ColorRole.ToolTipText: TEXT,
        QPalette.ColorRole.PlaceholderText: TEXT_MUTED,
        QPalette.ColorRole.Text: TEXT,
        QPalette.ColorRole.Button: RAISED,
        QPalette.ColorRole.ButtonText: TEXT,
        QPalette.ColorRole.BrightText: ON_ACCENT,
        QPalette.ColorRole.Light: BORDER_STRONG,
        QPalette.ColorRole.Midlight: BORDER,
        QPalette.ColorRole.Mid: BORDER,
        QPalette.ColorRole.Dark: BG,
        QPalette.ColorRole.Shadow: "#000000",
        QPalette.ColorRole.Highlight: ACCENT,
        QPalette.ColorRole.HighlightedText: ON_ACCENT,
        QPalette.ColorRole.Link: ACCENT_HOVER,
        QPalette.ColorRole.LinkVisited: ACCENT_HOVER,
    }
    for role, color in roles.items():
        p.setColor(role, QColor(color))
    disabled = QPalette.ColorGroup.Disabled
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text,
                 QPalette.ColorRole.ButtonText):
        p.setColor(disabled, role, QColor(TEXT_DISABLED))
    p.setColor(disabled, QPalette.ColorRole.Button, QColor(SURFACE))
    p.setColor(disabled, QPalette.ColorRole.Highlight, QColor(BORDER_STRONG))
    return p


STYLESHEET = f"""
* {{
    outline: none;
}}
QWidget {{
    color: {TEXT};
    selection-background-color: {ACCENT};
    selection-color: {ON_ACCENT};
}}
QMainWindow, QDialog {{
    background-color: {BG};
}}
QLabel {{
    background: transparent;
}}
QLabel:disabled {{
    color: {TEXT_DISABLED};
}}

/* --- botones --------------------------------------------------------------------- */
QPushButton {{
    background-color: {RAISED};
    color: {TEXT};
    border: 1px solid {BORDER_STRONG};
    border-radius: {RADIUS}px;
    padding: 6px 14px;
    min-height: 18px;
}}
QPushButton:hover {{
    background-color: {RAISED_HOVER};
    border-color: {ACCENT};
}}
QPushButton:pressed {{
    background-color: {ACCENT_SOFT};
    border-color: {ACCENT_PRESSED};
}}
QPushButton:focus {{
    border: 1px solid {ACCENT_HOVER};
}}
QPushButton:disabled {{
    background-color: {SURFACE};
    color: {TEXT_DISABLED};
    border-color: {BORDER};
}}
QPushButton[role="primary"] {{
    background-color: {ACCENT};
    color: {ON_ACCENT};
    border: 1px solid {ACCENT};
    font-weight: 600;
    padding: 6px 20px;
}}
QPushButton[role="primary"]:hover {{
    background-color: {ACCENT_HOVER};
    border-color: {ACCENT_HOVER};
}}
QPushButton[role="primary"]:pressed {{
    background-color: {ACCENT_PRESSED};
    border-color: {ACCENT_PRESSED};
}}
QPushButton[role="primary"]:focus {{
    border: 1px solid {TEXT};
}}
QPushButton[role="primary"]:disabled {{
    background-color: {ACCENT_SOFT};
    color: {TEXT_DISABLED};
    border-color: {ACCENT_SOFT};
}}
QPushButton[role="danger"] {{
    color: {ERROR};
    border-color: #6B2F3A;
}}
QPushButton[role="danger"]:hover {{
    background-color: {ERROR_BG};
    border-color: {ERROR};
}}

/* --- campos ---------------------------------------------------------------------- */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background-color: {SURFACE};
    color: {TEXT};
    border: 1px solid {BORDER_STRONG};
    border-radius: {RADIUS}px;
    padding: 5px 8px;
    selection-background-color: {ACCENT};
    selection-color: {ON_ACCENT};
}}
QPlainTextEdit, QTextEdit {{
    padding: 6px;
}}
QLineEdit:hover, QPlainTextEdit:hover, QTextEdit:hover, QSpinBox:hover,
QDoubleSpinBox:hover, QComboBox:hover {{
    border-color: {ACCENT_PRESSED};
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus,
QDoubleSpinBox:focus, QComboBox:focus {{
    border: 1px solid {ACCENT};
}}
QLineEdit:disabled, QPlainTextEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled,
QComboBox:disabled {{
    background-color: {BG};
    color: {TEXT_DISABLED};
    border-color: {BORDER};
}}
QComboBox QLineEdit {{
    border: none;
    padding: 0;
    background: transparent;
}}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 22px;
    border: none;
}}
QComboBox::down-arrow {{
    image: url("{{down}}");
    width: 12px;
    height: 12px;
    margin-right: 6px;
}}
QComboBox::down-arrow:hover, QComboBox::down-arrow:on {{
    image: url("{{down_hover}}");
}}
QComboBox QAbstractItemView {{
    background-color: {SURFACE};
    border: 1px solid {BORDER_STRONG};
    border-radius: {RADIUS}px;
    padding: 4px;
    selection-background-color: {ACCENT_SOFT};
    selection-color: {TEXT};
    outline: none;
}}
QSpinBox, QDoubleSpinBox {{
    padding-right: 22px;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button,
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border;
    width: 20px;
    border: none;
    background: transparent;
}}
QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-position: top right;
    margin-top: 3px;
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-position: bottom right;
    margin-bottom: 3px;
}}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: url("{{up}}");
    width: 10px;
    height: 10px;
}}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: url("{{down}}");
    width: 10px;
    height: 10px;
}}
QSpinBox::up-arrow:hover, QDoubleSpinBox::up-arrow:hover {{
    image: url("{{up_hover}}");
}}
QSpinBox::down-arrow:hover, QDoubleSpinBox::down-arrow:hover {{
    image: url("{{down_hover}}");
}}

/* --- casillas -------------------------------------------------------------------- */
QCheckBox, QRadioButton {{
    spacing: 8px;
    background: transparent;
}}
QCheckBox:disabled, QRadioButton:disabled {{
    color: {TEXT_DISABLED};
}}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 16px;
    height: 16px;
    background-color: {SURFACE};
    border: 1px solid {BORDER_STRONG};
}}
QCheckBox::indicator {{
    border-radius: 4px;
}}
QRadioButton::indicator {{
    border-radius: 9px;
}}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{
    border-color: {ACCENT_HOVER};
}}
QCheckBox::indicator:checked {{
    background-color: {ACCENT};
    border-color: {ACCENT};
    image: url("{{check}}");
}}
QRadioButton::indicator:checked {{
    border-color: {ACCENT};
    background-color: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
                                      stop:0 {ON_ACCENT}, stop:0.38 {ON_ACCENT},
                                      stop:0.48 {ACCENT}, stop:1 {ACCENT});
}}
QCheckBox::indicator:focus, QRadioButton::indicator:focus {{
    border-color: {ACCENT_HOVER};
}}
QCheckBox::indicator:disabled {{
    background-color: {BG};
    border-color: {BORDER};
}}

/* --- grupos, paneles y pestañas -------------------------------------------------- */
QGroupBox {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 10px;
    margin-top: 14px;
    padding: 14px 10px 8px 10px;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px;
    padding: 0 6px;
    color: {ACCENT_HOVER};
    font-weight: 600;
}}
QFrame[frameShape="6"] {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 10px;
}}
QScrollArea, QScrollArea > QWidget > QWidget {{
    background: transparent;
    border: none;
}}
QTabWidget::pane {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 10px;
    top: -1px;
    padding: 6px;
}}
QTabBar {{
    qproperty-drawBase: 0;
}}
QTabBar::tab {{
    background: transparent;
    color: {TEXT_MUTED};
    padding: 8px 14px;
    margin-right: 2px;
    border: none;
    border-bottom: 2px solid transparent;
}}
QTabBar::tab:hover {{
    color: {TEXT};
    border-bottom-color: {BORDER_STRONG};
}}
QTabBar::tab:selected {{
    color: {TEXT};
    border-bottom: 2px solid {ACCENT};
    font-weight: 600;
}}

/* --- listas y tablas ------------------------------------------------------------- */
QListView, QListWidget, QTableView, QTableWidget, QTreeView {{
    background-color: {SURFACE};
    alternate-background-color: {RAISED};
    border: 1px solid {BORDER};
    border-radius: {RADIUS}px;
    gridline-color: {BORDER};
    selection-background-color: {ACCENT_SOFT};
    selection-color: {TEXT};
    outline: none;
}}
QListView::item, QListWidget::item {{
    padding: 5px 8px;
    border-radius: 6px;
}}
QListView::item:hover, QListWidget::item:hover, QTableView::item:hover {{
    background-color: {RAISED};
}}
QListView::item:selected, QListWidget::item:selected, QTableView::item:selected {{
    background-color: {ACCENT_SOFT};
    color: {TEXT};
}}
QTableView::item {{
    padding: 4px 6px;
    border: none;
}}
QTableView {{
    gridline-color: transparent;
}}
QHeaderView {{
    background-color: {SURFACE};
    border: none;
}}
QHeaderView::section {{
    background-color: {RAISED};
    color: {TEXT_MUTED};
    font-weight: 600;
    padding: 6px 8px;
    border: none;
    border-bottom: 1px solid {BORDER_STRONG};
}}
QTableCornerButton::section {{
    background-color: {RAISED};
    border: none;
}}

/* --- barras de progreso y de desplazamiento -------------------------------------- */
QProgressBar {{
    background-color: {SURFACE};
    border: 1px solid {BORDER};
    border-radius: 7px;
    color: {TEXT};
    text-align: center;
    min-height: 14px;
    max-height: 14px;
    font-size: 11px;
}}
QProgressBar::chunk {{
    border-radius: 6px;
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                      stop:0 {ACCENT_PRESSED}, stop:1 {ACCENT_HOVER});
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{
    background: {BORDER_STRONG};
    border-radius: 3px;
    min-height: 24px;
    min-width: 24px;
}}
QScrollBar::handle:hover {{
    background: {ACCENT};
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0;
    height: 0;
    border: none;
    background: none;
}}
QScrollBar::add-page, QScrollBar::sub-page {{
    background: none;
}}

/* --- menús, barra de estado y globos de ayuda ------------------------------------ */
QMenuBar {{
    background-color: {BG};
    color: {TEXT};
}}
QMenuBar::item:selected {{
    background-color: {ACCENT_SOFT};
    border-radius: 6px;
}}
QMenu {{
    background-color: {SURFACE};
    border: 1px solid {BORDER_STRONG};
    border-radius: {RADIUS}px;
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 18px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background-color: {ACCENT_SOFT};
}}
QMenu::item:disabled {{
    color: {TEXT_DISABLED};
}}
QMenu::separator {{
    height: 1px;
    background: {BORDER};
    margin: 4px 8px;
}}
QStatusBar {{
    background-color: {SURFACE};
    border-top: 1px solid {BORDER};
    color: {TEXT_MUTED};
}}
QStatusBar::item {{
    border: none;
}}
QStatusBar QLabel {{
    color: {TEXT_MUTED};
    padding: 2px 8px;
}}
QToolTip {{
    background-color: {SURFACE};
    color: {TEXT};
    border: 1px solid {ACCENT};
    border-radius: 6px;
    padding: 5px 8px;
}}

/* --- piezas propias de la app ---------------------------------------------------- */
QLabel#docTitle {{
    font-size: 16px;
    font-weight: 700;
    color: {TEXT};
}}
QLabel#badge {{
    background-color: {ACCENT_SOFT};
    color: {ACCENT_HOVER};
    border: 1px solid {ACCENT_PRESSED};
    border-radius: 9px;
    padding: 2px 10px;
    min-height: 16px;
    max-height: 16px;
    font-size: 11px;
    font-weight: 600;
}}
QLabel#sentence {{
    border: 1px solid transparent;
    border-radius: 12px;
    padding: 6px 10px;
}}
QLabel#sentence[highlight="true"] {{
    background-color: #1C1530;
    border: 1px solid {BORDER_STRONG};
    border-left: 3px solid {ACCENT};
}}
QLabel#notice {{
    background-color: {ACCENT_SOFT};
    color: {TEXT};
    border: 1px solid {BORDER_STRONG};
    border-left: 3px solid {ACCENT};
    border-radius: {RADIUS}px;
    padding: 6px 10px;
}}
QLabel#notice[level="warn"] {{
    font-weight: 600;
    background-color: {WARN_BG};
    color: {WARN};
    border-color: #5C4520;
    border-left: 3px solid {WARN};
}}
QLabel#notice[level="error"] {{
    font-weight: 600;
    background-color: {ERROR_BG};
    color: {ERROR};
    border-color: #5C2730;
    border-left: 3px solid {ERROR};
}}
QLabel[role="error"] {{
    color: {ERROR};
}}
QLabel[role="warn"] {{
    color: {WARN};
}}
QLabel[role="secondary"] {{
    color: {TEXT_MUTED};
}}
"""


def repolish(widget: QWidget) -> None:
    """Vuelve a aplicar la QSS tras cambiar una propiedad dinámica (p. ej. `level`)."""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def _glyph(name: str, color: str, points: list[tuple[float, float]]) -> str:
    """Dibuja un trazo (marca o flecha) y devuelve su ruta: la QSS solo acepta archivos.

    Se dibuja con QPainter y se guarda en la carpeta temporal: no hay archivos que
    empaquetar. Si no se puede escribir, devuelve "" y el control queda sin ese dibujo.
    """
    size = 32  # se dibuja grande y Qt lo reduce: bordes suaves en pantallas Retina
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(color), size * 0.13)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        first, *rest = points
        path = QPainterPath(QPointF(first[0] * size, first[1] * size))
        for x, y in rest:
            path.lineTo(QPointF(x * size, y * size))
        painter.drawPath(path)
    finally:
        painter.end()
    target = Path(tempfile.gettempdir()) / f"lector-theme-{name}.png"
    if not pixmap.save(str(target), "PNG"):
        log.warning("No se pudo guardar el dibujo del tema en %s", target)
        return ""
    return target.as_posix()


_CHECK = [(0.24, 0.53), (0.42, 0.70), (0.76, 0.32)]
_DOWN = [(0.25, 0.38), (0.50, 0.63), (0.75, 0.38)]
_UP = [(0.25, 0.62), (0.50, 0.37), (0.75, 0.62)]


def stylesheet() -> str:
    """La QSS con las rutas de sus dibujos (marca de las casillas y flechas)."""
    glyphs = {
        "check": _glyph("check", ON_ACCENT, _CHECK),
        "down": _glyph("down", TEXT_MUTED, _DOWN),
        "down_hover": _glyph("down-hover", ACCENT_HOVER, _DOWN),
        "up": _glyph("up", TEXT_MUTED, _UP),
        "up_hover": _glyph("up-hover", ACCENT_HOVER, _UP),
    }
    sheet = STYLESHEET
    for key, path in glyphs.items():
        sheet = sheet.replace("{" + key + "}", path)
    return sheet


def apply_theme(app: QApplication) -> None:
    """Fusion + paleta oscura + hoja de estilo de la app."""
    fusion = QStyleFactory.create("Fusion")
    if fusion is not None:
        app.setStyle(fusion)
    app.setPalette(build_palette())
    app.setStyleSheet(stylesheet())
