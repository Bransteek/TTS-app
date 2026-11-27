"""Diálogo «Pegar texto»: un texto largo que se lee como un documento de un capítulo."""
from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class PasteTextDialog(QDialog):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Pegar texto")
        self.resize(560, 420)
        self.text_edit = QPlainTextEdit()
        self.read_button = QPushButton("Leer")
        self.read_button.setDefault(True)
        self.read_button.setProperty("role", "primary")
        self.read_button.setEnabled(False)
        self.cancel_button = QPushButton("Cancelar")
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.cancel_button)
        row.addWidget(self.read_button)
        layout = QVBoxLayout(self)
        layout.addWidget(self.text_edit, 1)
        layout.addLayout(row)
        self.text_edit.textChanged.connect(
            lambda: self.read_button.setEnabled(bool(self.text().strip())))
        self.read_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)

    def text(self) -> str:
        return self.text_edit.toPlainText()
