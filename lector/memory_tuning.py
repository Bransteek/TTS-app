"""Que en macOS la memoria de los modelos se devuelva al sistema al soltarlos.

El asignador de macOS guarda los bloques grandes liberados para reutilizarlos, y siguen
contando como memoria de la app. Medido con el traductor (2026-11-30):

- cargado: 208 MB → 138 MB; tras soltarlo: 208 MB → 30 MB;
- con la voz Piper: 285 MB → 127 MB; tras soltarla: 284 MB → 48 MB;
- coste: traducir un capítulo tarda ~10 % más (3,7 s → 4,1 s); Piper igual.

macOS solo lee `MallocLargeCache` al arrancar el proceso, así que hay que relanzarlo
con la variable puesta antes de cargar nada pesado.
"""
from __future__ import annotations

import logging
import os
import sys
from collections.abc import Callable, Mapping, Sequence

log = logging.getLogger(__name__)

MALLOC_VAR = "MallocLargeCache"

Exec = Callable[[str, Sequence[str], Mapping[str, str]], object]


def ensure_malloc_tuning(
    environ: Mapping[str, str] | None = None,
    argv: Sequence[str] | None = None,
    platform: str | None = None,
    executable: str | None = None,
    execve: Exec = os.execve,
) -> None:
    """En macOS, relanza el proceso una vez con `MallocLargeCache=0`. Si falla, sigue."""
    environ = os.environ if environ is None else environ
    platform = sys.platform if platform is None else platform
    if platform != "darwin" or MALLOC_VAR in environ:
        return
    executable = sys.executable if executable is None else executable
    argv = sys.argv if argv is None else argv
    try:
        execve(executable, [executable, *argv], {**environ, MALLOC_VAR: "0"})
    except OSError:
        log.warning("No se pudo relanzar con %s=0; se sigue sin él", MALLOC_VAR, exc_info=True)
