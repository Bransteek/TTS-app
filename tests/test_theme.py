"""Tema negro y morado: estilo Fusion, paleta oscura, QSS central y roles de los botones."""
from __future__ import annotations

import pytest
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication

from lector.ui import theme
from lector.ui.paste_dialog import PasteTextDialog
from tests.test_ui import (
    conn,  # noqa: F401
    ctl,  # noqa: F401
    make_window,  # noqa: F401
    worker,  # noqa: F401
)


@pytest.fixture
def themed(qapp):
    """Aplica el tema y deja la app como estaba (no contamina las demás pruebas)."""
    style, palette, sheet = qapp.style().name(), QPalette(qapp.palette()), qapp.styleSheet()
    theme.apply_theme(qapp)
    yield qapp
    qapp.setStyleSheet(sheet)
    qapp.setPalette(palette)
    qapp.setStyle(style)


def test_apply_theme_sets_fusion_dark_palette_and_accent(themed: QApplication):
    sheet = themed.styleSheet()
    themed.setStyleSheet("")  # con QSS, `style()` es el envoltorio de la hoja de estilo
    assert themed.style().name().lower() == "fusion"
    themed.setStyleSheet(sheet)
    window = themed.palette().color(QPalette.ColorRole.Window)
    assert window.lightness() < 40  # casi negro
    assert themed.palette().color(QPalette.ColorRole.Highlight).name() == theme.ACCENT.lower()
    assert theme.ACCENT in sheet
    assert "{check}" not in sheet and "{down}" not in sheet  # dibujos resueltos


def test_text_contrast_is_readable():
    def luminance(hex_color: str) -> float:
        channels = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]

    def ratio(a: str, b: str) -> float:
        hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
        return (hi + 0.05) / (lo + 0.05)

    for fg in (theme.TEXT, theme.TEXT_MUTED, theme.WARN, theme.ERROR, theme.ACCENT_HOVER):
        assert ratio(fg, theme.SURFACE) >= 4.5, fg  # WCAG AA
    assert ratio(theme.ON_ACCENT, theme.ACCENT) >= 4.0  # «Leer»: texto seminegrita


def test_primary_actions_have_primary_role(qtbot, make_window):
    window = make_window()
    assert window.read_button.property("role") == "primary"
    assert window.controls.play_pause_button.property("role") == "primary"
    assert window.translated_label.objectName() == "badge"
    paste = PasteTextDialog()
    qtbot.addWidget(paste)
    assert paste.read_button.property("role") == "primary"


def test_notice_level_drives_style(qtbot, make_window):
    window = make_window()
    window.show_notice("Algo falló", "error")
    assert window.notice_label.objectName() == "notice"
    assert window.notice_label.property("level") == "error"
    window.show_notice("Todo bien")
    assert window.notice_label.property("level") == "info"
