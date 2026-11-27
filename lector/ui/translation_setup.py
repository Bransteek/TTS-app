"""Pestaña «Traducción» de la configuración: estado, descarga y borrado del traductor local.

Hilos: nada de esto hace E/S en el hilo de Qt. El estado se lee, la descarga corre y el
borrado se ejecuta en el hilo de trabajo; los resultados vuelven con `run_job`.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import logging

from PySide6.QtCore import QObject, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from lector.services.worker import AsyncWorker
from lector.translate import TranslationTools
from lector.ui.jobs import error_text, run_job

__all__ = ["TranslationPanel", "TranslatorDownloads"]

log = logging.getLogger(__name__)

STATUS_INSTALLED = "Instalado ({mb} MB en disco)."
STATUS_MISSING = "No instalado. Se descargará solo (88 MB) cuando una obra en inglés lo necesite."
STATUS_DOWNLOADING = "Descargando… {percent} %"
CONFIRM_DELETE = "¿Borrar el traductor? Se volverá a descargar (88 MB) cuando una obra lo necesite."
DOWNLOAD_FAILED = (
    "No se pudo descargar el traductor. Revisa tu conexión a internet e inténtalo de nuevo."
)
DELETE_FAILED = "No se pudo borrar el traductor. Inténtalo de nuevo."
HELP_TEXT = (
    "El traductor funciona en tu equipo, sin internet: convierte al español las obras "
    "en inglés antes de leerlas."
)


class TranslatorDownloads(QObject):
    """Descarga del traductor en el trabajador; `progress(fracción)` y `finished(ok, mensaje)`."""

    progress = Signal(float)
    finished = Signal(bool, str)
    _raw_progress = Signal(float)  # emitida desde el hilo de trabajo

    def __init__(self, worker: AsyncWorker, tools: TranslationTools,
                 parent: QObject | None = None):
        super().__init__(parent)
        self._worker = worker
        self._tools = tools
        self._future: concurrent.futures.Future | None = None
        self._fraction = 0.0
        self._raw_progress.connect(self._on_raw_progress)  # en cola: el emisor es otro hilo

    def is_active(self) -> bool:
        return self._future is not None

    def fraction(self) -> float | None:
        return self._fraction if self._future is not None else None

    def start(self) -> bool:
        """Empieza a descargar; False si ya se estaba descargando o no se pudo."""
        if self._future is not None:
            return False
        last = [-1]

        def report(fraction: float) -> None:  # hilo de trabajo
            pct = int(fraction * 100)
            if pct == last[0]:
                return
            last[0] = pct
            try:
                self._raw_progress.emit(fraction)
            except RuntimeError:  # la interfaz ya se cerró
                pass

        future = run_job(self._worker, self._tools.manager.download(report),
                         lambda _r: self._done(future, None),
                         lambda exc: self._done(future, exc))
        if future is None:
            return False
        self._future = future
        self._fraction = 0.0
        return True

    @Slot(float)
    def _on_raw_progress(self, fraction: float) -> None:
        if self._future is not None:
            self._fraction = fraction
            self.progress.emit(fraction)

    def _done(self, future, exc: BaseException | None) -> None:
        if self._future is not future:
            return
        self._future = None
        if exc is None:
            self.finished.emit(True, "")
        elif isinstance(exc, asyncio.CancelledError):
            self.finished.emit(False, "")
        else:
            log.warning("No se pudo descargar el traductor",
                        exc_info=(type(exc), exc, exc.__traceback__))
            self.finished.emit(False, error_text(exc) or DOWNLOAD_FAILED)


class TranslationPanel(QWidget):
    """Estado del traductor, «Descargar ahora» y «Borrar el traductor»."""

    def __init__(self, worker: AsyncWorker, tools: TranslationTools,
                 downloads: TranslatorDownloads, parent: QWidget | None = None):
        super().__init__(parent)
        self._worker = worker
        self._tools = tools
        self._downloads = downloads
        self._installed = False
        self._size = 0
        self._busy = False  # borrando
        self._external = False  # descarga que no empezó este panel
        self._poll = QTimer(self)
        self._poll.setInterval(1000)
        self._poll.timeout.connect(self._poll_state)  # ve la descarga automática del controlador
        self.loaded = False

        help_label = QLabel(HELP_TEXT)
        help_label.setWordWrap(True)
        help_label.setProperty("role", "secondary")
        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        self.error_label.setProperty("role", "error")
        self.error_label.hide()
        self.download_button = QPushButton("Descargar ahora")
        self.download_button.setProperty("role", "primary")
        self.delete_button = QPushButton("Borrar el traductor")
        self.delete_button.setProperty("role", "danger")
        self.download_button.hide()
        self.delete_button.hide()
        layout = QVBoxLayout(self)
        layout.addWidget(help_label)
        layout.addWidget(self.status_label)
        layout.addWidget(self.error_label)
        layout.addWidget(self.download_button)
        layout.addWidget(self.delete_button)
        layout.addStretch(1)

        self.download_button.clicked.connect(self._on_download)
        self.delete_button.clicked.connect(self._on_delete)
        downloads.progress.connect(self._on_progress)
        downloads.finished.connect(self._on_finished)
        self.refresh()

    # --- estado -------------------------------------------------------------------------

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._poll.start()  # solo mira mientras la pestaña se ve
        self.refresh()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._poll.stop()
        super().hideEvent(event)

    @Slot()
    def _poll_state(self) -> None:
        if not self._busy and not self._downloads.is_active():
            self.refresh()

    def refresh(self) -> None:
        run_job(self._worker, self._read_state(), self._show_state, lambda _e: None)

    async def _read_state(self) -> tuple[bool, int, bool]:
        manager = self._tools.manager
        downloading = manager.downloading

        def read() -> tuple[bool, int]:
            installed = manager.is_installed()
            return installed, manager.installed_bytes() if installed else 0

        installed, size = await asyncio.to_thread(read)
        return installed, size, downloading

    def _show_state(self, state: tuple[bool, int, bool]) -> None:
        self._installed, size, self._external = state
        self.loaded = True
        self._render(size)

    def _render(self, size: int | None = None) -> None:
        if size is not None:
            self._size = size
        downloading = self._downloads.is_active()
        if downloading:
            pct = int((self._downloads.fraction() or 0.0) * 100)
            self.status_label.setText(STATUS_DOWNLOADING.format(percent=pct))
        elif self._external:
            self.status_label.setText("Descargando…")
            downloading = True
        elif self._installed:
            mb = max(1, round(self._size / 1_000_000))
            self.status_label.setText(STATUS_INSTALLED.format(mb=mb))
        else:
            self.status_label.setText(STATUS_MISSING)
        self.download_button.setVisible(not self._installed and not downloading)
        self.delete_button.setVisible(self._installed and not downloading)
        self.delete_button.setEnabled(not self._busy)

    # --- descarga -----------------------------------------------------------------------

    @Slot()
    def _on_download(self) -> None:
        self.error_label.hide()
        self._downloads.start()
        self._render()

    @Slot(float)
    def _on_progress(self, _fraction: float) -> None:
        self._render()

    @Slot(bool, str)
    def _on_finished(self, ok: bool, message: str) -> None:
        if not ok and message:
            self.error_label.setText(message)
            self.error_label.show()
        self._render()
        self.refresh()

    # --- borrado ------------------------------------------------------------------------

    @Slot()
    def _on_delete(self) -> None:
        if self._busy:
            return
        answer = QMessageBox.question(self, "Borrar el traductor", CONFIRM_DELETE)
        if answer != QMessageBox.StandardButton.Yes:
            return
        self._busy = True
        self._render()
        run_job(self._worker, self._delete(), self._deleted, self._delete_failed)

    async def _delete(self) -> None:
        await asyncio.to_thread(self._tools.translator.unload)  # espera un lote en curso
        await self._tools.manager.remove()  # tras una descarga en curso, no durante

    def _deleted(self, _result) -> None:
        self._busy = False
        self.refresh()

    def _delete_failed(self, exc: BaseException) -> None:
        self._busy = False
        self.error_label.setText(error_text(exc) or DELETE_FAILED)
        self.error_label.show()
        self.refresh()
