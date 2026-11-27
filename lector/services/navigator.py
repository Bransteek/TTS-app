"""Navegación entre capítulos con caché, precarga y espera de red."""
from __future__ import annotations

import asyncio
import dataclasses
import logging
from collections import OrderedDict, deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import TypeVar

from lector.content.base import ContentSource
from lector.errors import (
    AmbiguousNextChapter, ChapterLoopDetected, LectorError, PageIncomplete, TranslationFailed,
)
from lector.models import Chapter, ChapterRef, Document, SourceKind
from lector.persistence.repositories import ChapterRepo

log = logging.getLogger(__name__)

T = TypeVar("T")

# Pasa un capítulo original al idioma de lectura (la traducción local).
Localize = Callable[[Chapter], Awaitable[Chapter]]

_FIRST_WAIT_S = 1.0
TEXT_WRITE_DRAIN_S = 5.0  # tope de espera de las escrituras con texto al dejar de guardarlo


class TextWrites:
    """Escrituras en un hilo que pueden llevar el texto del capítulo.

    Al dejar de guardar el texto se esperan las que ya estaban en marcha con el valor
    anterior: así un borrado posterior no lo ve reaparecer.
    """

    def __init__(self) -> None:
        self._pending: set[asyncio.Future] = set()

    async def run(self, fn: Callable[..., T], *args, with_text: bool) -> T:
        future = asyncio.ensure_future(asyncio.to_thread(fn, *args))
        # Si quien espera se cancela, el hilo sigue: su error no debe quedar sin recoger.
        future.add_done_callback(lambda f: f.cancelled() or f.exception())
        if with_text:
            self._pending.add(future)
            future.add_done_callback(self._pending.discard)
        return await asyncio.shield(future)

    async def drain(self, timeout: float = TEXT_WRITE_DRAIN_S) -> None:
        if not self._pending:
            return
        _done, pending = await asyncio.wait(set(self._pending), timeout=timeout)
        if pending:
            log.warning("Quedan %d escrituras de texto sin terminar", len(pending))


class _Wait:
    """Estado de espera de una operación en primer plano."""

    waiting = False


class ChapterNavigator:
    def __init__(
        self,
        source: ContentSource,
        document: Document,
        chapter_repo: ChapterRepo,
        store_text: bool,
        prefetch_ahead: int = 2,
        wait_max_s: float = 60,
        sleep=asyncio.sleep,
        *,
        localize: Localize | None = None,
    ):
        if wait_max_s <= 0:
            raise ValueError("wait_max_s debe ser mayor que 0")
        if prefetch_ahead < 0:
            raise ValueError("prefetch_ahead no puede ser negativo")
        self._source = source
        self._document = document
        self._repo = chapter_repo
        self._store_text = store_text
        self._writes = TextWrites()
        self._prefetch_ahead = prefetch_ahead
        self._wait_max_s = wait_max_s
        self._sleep = sleep
        self._localize = localize
        self._cache: OrderedDict[str, Chapter] = OrderedDict()
        # locator final -> huella del original de una traducción en caché (ver `_reload`).
        self._sources: dict[str, tuple] = {}
        self._cache_size = prefetch_ahead + 2
        # locator pedido -> locator final, cuando una redirección los distingue.
        self._alias: dict[str, str] = {}
        # locator -> [candado, usuarios]; se borra al terminar la última carga.
        self._locks: dict[str, list] = {}
        self._prefetch_task: asyncio.Task | None = None
        self.prefetch_errors: deque[LectorError] = deque(maxlen=10)
        self.visited: set[str] = set()
        self.on_waiting: Callable[[bool], None] = lambda waiting: None
        # Avisa del principio y el final de cada traducción en primer plano.
        self.on_translating: Callable[[bool], None] = lambda translating: None

    @property
    def translates(self) -> bool:
        return self._localize is not None

    # --- API pública ---

    async def get(self, ref: ChapterRef) -> Chapter:
        wait = _Wait()
        try:
            return await self._get(ref, wait)
        finally:
            self._end_wait(wait)

    async def next_of(self, chapter: Chapter) -> Chapter | None:
        wait = _Wait()
        try:
            nxt = await self._resolve_next(chapter, wait)
            if nxt is None:
                return None
            if self._is_visited(nxt.locator):
                raise ChapterLoopDetected()
            loaded = await self._get(nxt, wait)
            if self._is_visited(loaded.ref.locator):  # redirección a uno ya leído
                raise ChapterLoopDetected()
            return loaded
        finally:
            self._end_wait(wait)

    async def prev_of(self, chapter: Chapter) -> Chapter | None:
        if chapter.prev_ref is None:
            return None
        previous = await self.get(chapter.prev_ref)
        # Retroceder rompe el recorrido hacia adelante: no es un ciclo.
        self.reset_visited(previous.ref)
        return previous

    async def adopt(self, chapter: Chapter) -> Chapter:
        """Entrega en el modo del navegador un capítulo que llega de fuera de él."""
        if not self.translates:
            if not chapter.translated:
                return chapter
            return await self.get(chapter.ref)  # el original
        locator = chapter.ref.locator
        async with self._locked(locator):
            if chapter.translated:
                self._remember(chapter, locator)
                return chapter
            cached = self._cached(locator)
            if cached is not None:
                return cached
            return await self._admit(chapter, locator, foreground=True)

    def ready(self, chapter: Chapter) -> bool:
        """Si el capítulo ya está en el modo del navegador (traducido o no)."""
        return chapter.translated == self.translates

    async def run_waiting(self, attempt: Callable[[], Awaitable[T]]) -> T:
        """Reintenta en primer plano (avisando de la espera) un trabajo ajeno a los capítulos."""
        wait = _Wait()
        try:
            return await self._with_wait(attempt, wait)
        finally:
            self._end_wait(wait)

    def mark_visited(self, ref: ChapterRef) -> None:
        self.visited.add(ref.locator)

    async def set_store_text(self, on: bool) -> None:
        """Guardar o no el texto desde ya; al desactivarlo espera lo que se estaba guardando."""
        self._store_text = on
        if not on:
            await self._writes.drain()

    def reset_visited(self, ref: ChapterRef | None = None) -> None:
        self.visited.clear()
        if ref is not None:
            self.visited.add(ref.locator)

    def start_prefetch(self, chapter: Chapter) -> None:
        if self._prefetch_task is not None:
            self._prefetch_task.cancel()
        self._prefetch_task = asyncio.create_task(
            self._prefetch(chapter), name="lector:prefetch"
        )

    async def close(self) -> None:
        task, self._prefetch_task = self._prefetch_task, None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            current = asyncio.current_task()
            if current is not None and current.cancelling():
                raise

    # --- internos ---

    def _canon(self, locator: str) -> str:
        return self._alias.get(locator, locator)

    def _is_visited(self, locator: str) -> bool:
        target = self._canon(locator)
        return any(self._canon(v) == target for v in self.visited)

    async def _get(self, ref: ChapterRef, wait: _Wait) -> Chapter:
        return await self._with_wait(lambda: self._load_once(ref, True), wait)

    async def _resolve_next(self, chapter: Chapter, wait: _Wait) -> ChapterRef | None:
        if chapter.next_candidates:
            raise AmbiguousNextChapter(list(chapter.next_candidates))
        if chapter.next_ref is not None:
            return chapter.next_ref
        if self._document.kind != SourceKind.URL:
            return None
        # Web: puede haberse publicado un capítulo nuevo desde que se guardó.
        try:
            fresh = await self._with_wait(lambda: self._reload(chapter.ref), wait)
        except TranslationFailed:
            raise  # no es el final de la novela: la lectura se pausa con aviso
        except LectorError as exc:  # no recuperable: gana la copia guardada
            log.warning("No se pudo revisar el capítulo %s: %s", chapter.ref.locator, exc)
            return None
        if fresh.next_candidates:
            raise AmbiguousNextChapter(list(fresh.next_candidates))
        return fresh.next_ref

    async def _reload(self, ref: ChapterRef) -> Chapter:
        async with self._locked(ref.locator):
            fresh = await self._source.load_chapter(ref)
            await self._persist(fresh)
            final = fresh.ref.locator
            cached = self._cache.get(final)
            if (cached is not None and cached.translated
                    and self._sources.get(final) == _fingerprint(fresh)):
                # El texto no cambió: basta con la navegación nueva, sin volver a traducir.
                updated = dataclasses.replace(
                    cached,
                    next_ref=fresh.next_ref,
                    prev_ref=fresh.prev_ref,
                    next_candidates=list(fresh.next_candidates),
                )
                self._remember(updated, ref.locator, source=_fingerprint(fresh))
                return updated
            return await self._admit(fresh, ref.locator, foreground=True)

    @asynccontextmanager
    async def _locked(self, locator: str) -> AsyncIterator[None]:
        """Candado por locator: una sola carga (y traducción) a la vez de cada capítulo."""
        entry = self._locks.setdefault(locator, [asyncio.Lock(), 0])
        entry[1] += 1
        try:
            async with entry[0]:
                yield
        finally:
            entry[1] -= 1
            if entry[1] == 0 and self._locks.get(locator) is entry:
                del self._locks[locator]

    def _cached(self, locator: str) -> Chapter | None:
        key = self._canon(locator)
        cached = self._cache.get(key)
        if cached is not None:
            self._cache.move_to_end(key)
        return cached

    async def _load_once(self, ref: ChapterRef, foreground: bool) -> Chapter:
        async with self._locked(ref.locator):
            cached = self._cached(ref.locator)
            if cached is not None:
                return cached
            stored = await self._read_stored(ref.locator)
            if stored is not None:
                return await self._admit(stored, ref.locator, foreground)
            chapter = await self._source.load_chapter(ref)
            await self._persist(chapter)  # se guarda el original, nunca la traducción
            return await self._admit(chapter, ref.locator, foreground)

    async def _admit(self, original: Chapter, requested: str, foreground: bool) -> Chapter:
        """Único punto que traduce: pasa el original al modo del navegador y lo recuerda."""
        chapter, source = original, None
        if self._localize is not None:
            if foreground:
                self._notify_translating(True)
            try:
                chapter = await self._localize(original)
            finally:
                if foreground:
                    self._notify_translating(False)
            source = _fingerprint(original)
        self._remember(chapter, requested, source=source)
        return chapter

    async def _read_stored(self, locator: str) -> Chapter | None:
        try:
            return await asyncio.to_thread(self._repo.get_text, self._document.doc_id, locator)
        except Exception as exc:
            log.warning("No se pudo leer el capítulo %s guardado: %s", locator, exc)
            return None

    async def _persist(self, chapter: Chapter) -> None:
        # El valor vivo: puede cambiar durante la lectura. Un texto pegado no tiene otra
        # fuente que el repositorio, así que se guarda siempre.
        store = self._store_text or self._document.kind == SourceKind.TEXT
        try:
            await self._writes.run(
                self._repo.save, self._document.doc_id, chapter, store, with_text=store
            )
        except LectorError as exc:
            log.warning("No se pudo guardar el capítulo %s: %s", chapter.ref.locator, exc)

    def _remember(self, chapter: Chapter, requested: str, source: tuple | None = None) -> None:
        """Guarda en caché; `source` es la huella del original si `chapter` es su traducción."""
        final = chapter.ref.locator
        if requested != final:
            self._alias[requested] = final
        self._cache[final] = chapter
        self._cache.move_to_end(final)
        if source is None:
            self._sources.pop(final, None)
        else:
            self._sources[final] = source
        while len(self._cache) > self._cache_size:
            evicted, _ = self._cache.popitem(last=False)
            self._sources.pop(evicted, None)

    def _notify(self, waiting: bool) -> None:
        try:
            self.on_waiting(waiting)
        except Exception:
            log.exception("El aviso de espera de red falló")

    def _notify_translating(self, translating: bool) -> None:
        try:
            self.on_translating(translating)
        except Exception:
            log.exception("El aviso de traducción falló")

    def _end_wait(self, wait: _Wait) -> None:
        if wait.waiting:
            wait.waiting = False
            self._notify(False)

    async def _with_wait(
        self, attempt: Callable[[], Awaitable[T]], wait: _Wait | None
    ) -> T:
        """Reintenta sin límite los errores recuperables con espera creciente.

        - Si el error trae `retry_after` (Retry-After del servidor), se espera al
          menos eso, sin pasar nunca de `wait_max_s`.
        - `PageIncomplete` (página sin el texto del capítulo) es la excepción al «sin
          límite»: tras `RETRY_BUDGET_S` segundos de espera acumulada se lanza su
          error definitivo.

        Con `wait` avisa (una vez) de que empieza la espera; el que creó `wait`
        avisa del final. Sin `wait` (precarga) no avisa nunca.
        """
        delay = _FIRST_WAIT_S
        incomplete_waited = 0.0
        while True:
            try:
                return await attempt()
            except LectorError as exc:
                if not exc.recoverable:
                    raise
                pause = min(max(delay, getattr(exc, "retry_after", None) or 0), self._wait_max_s)
                if isinstance(exc, PageIncomplete):
                    if incomplete_waited >= exc.RETRY_BUDGET_S:
                        raise exc.final from exc
                    incomplete_waited += pause
            if wait is not None and not wait.waiting:
                wait.waiting = True
                self._notify(True)
            await self._sleep(pause)
            delay = min(delay * 2, self._wait_max_s)

    async def _prefetch(self, chapter: Chapter) -> None:
        current = chapter
        try:
            for _ in range(self._prefetch_ahead):
                ref = current.next_ref
                if ref is None or current.next_candidates:
                    return
                current = await self._with_wait(
                    lambda ref=ref: self._load_once(ref, False), None
                )
        except asyncio.CancelledError:
            raise
        except LectorError as exc:
            # Un get en primer plano volverá a pedirlo y verá el error.
            self.prefetch_errors.append(exc)
        except Exception:
            log.exception("La precarga de capítulos falló")


def _fingerprint(chapter: Chapter) -> tuple:
    """Lo que se traduce de un original: si no cambia, la traducción sigue valiendo."""
    return chapter.title, tuple((p.text, p.page) for p in chapter.paragraphs)
