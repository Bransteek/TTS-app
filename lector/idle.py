"""Liberar un modelo pesado cuando lleva un rato sin usarse.

El traductor (~365 MB) y la voz Piper (~190 MB) se cargan al primer uso; sin esto
se quedaban en memoria hasta cerrar la app aunque no se volvieran a usar.
"""
from __future__ import annotations

import threading
import time
from collections.abc import Callable


class IdleRelease:
    """Avisa a `release` cuando pasan `seconds` desde el último `touch()`.

    `release` debe tomar el candado del dueño y comprobar `idle_for()` antes de soltar
    nada: si el temporizador vence mientras el modelo se usa, espera al candado y, al
    tomarlo, el uso ya habrá marcado `touch()` y no se libera.
    """

    def __init__(self, seconds: float, release: Callable[[], None]):
        self._seconds = seconds
        self._release = release
        self._last = time.monotonic()
        self._timer: threading.Timer | None = None
        self._guard = threading.Lock()

    def touch(self) -> None:
        with self._guard:
            self._last = time.monotonic()
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(self._seconds, self._release)
            self._timer.daemon = True  # nunca retrasa el cierre de la app
            self._timer.start()

    def expired(self) -> bool:
        with self._guard:
            return time.monotonic() - self._last >= self._seconds

    def cancel(self) -> None:
        with self._guard:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
