"""El navegador entrega los capítulos traducidos cuando la obra se lee en español."""
from __future__ import annotations

import asyncio

import pytest

from lector.errors import PageUnreachable, TranslationFailed
from lector.models import SourceKind
from lector.translate.localize import localize
from tests.controller_rig import Outage
from tests.fakes import FakeClock, FakeSource, FakeTranslator
from tests.test_navigator import chain, chapter, conn, make_nav, ref, repo, settle  # noqa: F401


def translating_nav(source, repo, translator, **kw):
    return make_nav(source, repo, localize=lambda ch: localize(ch, translator), **kw)


def texts_sent(translator: FakeTranslator) -> list[str]:
    return [call[0] for call in translator.calls]


async def test_get_returns_translated_and_caches(repo):
    translator = FakeTranslator()
    nav = translating_nav(FakeSource(chain(2)), repo, translator)
    assert nav.translates
    got = await nav.get(ref(1))
    assert got.translated is True
    assert got.text == "TEXTO DEL CAPÍTULO 1."
    assert got.title == "CAP 1"
    again = await nav.get(ref(1))
    assert again is got
    assert len(translator.calls) == 1


async def test_persists_original(repo):
    nav = translating_nav(FakeSource(chain(2)), repo, FakeTranslator())
    await nav.get(ref(1))
    stored = repo.get_text("doc1", ref(1).locator)
    assert stored.text == "Texto del capítulo 1."
    assert stored.translated is False


async def test_stored_text_translated_offline(repo):
    repo.save("doc1", chapter(1, nxt=2), True)
    source = FakeSource(chain(2))
    source.failures = Outage(PageUnreachable())
    nav = translating_nav(source, repo, FakeTranslator())
    got = await nav.get(ref(1))
    assert got.translated is True
    assert got.text == "TEXTO DEL CAPÍTULO 1."
    assert source.loads == []


async def test_prefetch_translates_ahead(repo):
    translator = FakeTranslator()
    nav = translating_nav(FakeSource(chain(5)), repo, translator, prefetch_ahead=2)
    first = await nav.get(ref(1))
    nav.start_prefetch(first)
    await settle(nav)
    assert texts_sent(translator) == [
        "Texto del capítulo 1.", "Texto del capítulo 2.", "Texto del capítulo 3.",
    ]
    second = await nav.next_of(first)
    assert second.ref == ref(2)
    assert second.translated is True
    assert second.text == "TEXTO DEL CAPÍTULO 2."
    assert len(translator.calls) == 3
    await nav.close()


async def test_reload_at_end_is_translated(repo):
    repo.save("doc1", chapter(1), True)  # guardado sin «siguiente»
    source = FakeSource({ref(1).locator: chapter(1, nxt=2), ref(2).locator: chapter(2, prev=1)})
    nav = translating_nav(source, repo, FakeTranslator(), kind=SourceKind.URL)
    first = await nav.get(ref(1))
    assert first.next_ref is None
    nxt = await nav.next_of(first)
    assert nxt.ref == ref(2)
    assert nxt.translated is True
    assert nxt.text == "TEXTO DEL CAPÍTULO 2."
    again = await nav.get(ref(1))
    assert again.translated is True  # la recarga no dejó el original en la caché
    assert again.text == "TEXTO DEL CAPÍTULO 1."
    assert again.next_ref == ref(2)


async def test_reload_translation_failure_surfaces(repo):
    repo.save("doc1", chapter(1), True)
    source = FakeSource({ref(1).locator: chapter(1, nxt=2), ref(2).locator: chapter(2, prev=1)})
    translator = FakeTranslator()
    nav = translating_nav(source, repo, translator, kind=SourceKind.URL)
    first = await nav.get(ref(1))
    translator.failures = [TranslationFailed()]
    with pytest.raises(TranslationFailed):  # no se confunde con el final de la novela
        await nav.next_of(first)


async def test_prev_of_translated(repo):
    translator = FakeTranslator()
    nav = translating_nav(FakeSource(chain(3)), repo, translator)
    second = await nav.get(ref(2))
    previous = await nav.prev_of(second)
    assert previous.ref == ref(1)
    assert previous.translated is True
    assert previous.text == "TEXTO DEL CAPÍTULO 1."


async def test_adopt_modes(repo):
    # 1) Modo traducir y ya traducido: se recuerda tal cual.
    translator = FakeTranslator()
    nav = translating_nav(FakeSource(chain(3)), repo, translator)
    done = await localize(chapter(1, nxt=2), FakeTranslator())
    assert await nav.adopt(done) is done
    assert translator.calls == []
    assert await nav.get(ref(1)) is done
    assert nav.ready(done)

    # 2) Modo traducir y sin traducir: se traduce una vez; después sale de la caché.
    original = chapter(2, nxt=3, prev=1)
    assert not nav.ready(original)
    adopted = await nav.adopt(original)
    assert adopted.translated is True
    assert adopted.text == "TEXTO DEL CAPÍTULO 2."
    assert len(translator.calls) == 1
    assert await nav.adopt(original) is adopted
    assert len(translator.calls) == 1

    # 3) Sin traducir y original: tal cual.
    source = FakeSource(chain(3))
    plain = make_nav(source, repo)
    assert not plain.translates
    first = chapter(1, nxt=2)
    assert await plain.adopt(first) is first
    assert plain.ready(first)

    # 4) Sin traducir y traducido: el original, desde el texto guardado.
    repo.save("doc1", chapter(3, prev=2), True)
    translated3 = await localize(chapter(3, prev=2), FakeTranslator())
    assert not plain.ready(translated3)
    back = await plain.adopt(translated3)
    assert back.translated is False
    assert back.text == "Texto del capítulo 3."
    assert source.loads == []


async def test_adopt_and_prefetch_translate_once(repo):
    gate = asyncio.Event()
    translator = FakeTranslator(gate=gate)
    nav = translating_nav(FakeSource(chain(3)), repo, translator, prefetch_ahead=1)
    nav.start_prefetch(chapter(1, nxt=2))
    adopting = asyncio.create_task(nav.adopt(chapter(2, nxt=3, prev=1)))
    await asyncio.sleep(0.05)
    gate.set()
    adopted = await adopting
    await settle(nav)
    assert adopted.translated is True
    assert texts_sent(translator).count("Texto del capítulo 2.") == 1
    assert translator.max_active == 1
    await nav.close()


async def test_translation_failure_not_retried(repo):
    clock = FakeClock()
    translator = FakeTranslator(failures=[TranslationFailed()])
    nav = translating_nav(FakeSource(chain(2)), repo, translator, clock=clock)
    events = []
    nav.on_waiting = events.append
    with pytest.raises(TranslationFailed):
        await nav.get(ref(1))
    assert clock.sleeps == []
    assert True not in events
    assert len(translator.calls) == 1


async def test_on_translating_foreground_only(repo):
    nav = translating_nav(FakeSource(chain(5)), repo, FakeTranslator())
    events = []
    nav.on_translating = events.append
    first = await nav.get(ref(1))
    assert events == [True, False]
    nav.start_prefetch(first)
    await settle(nav)
    assert events == [True, False]
    await nav.get(ref(1))
    assert events == [True, False]
    await nav.close()


async def test_on_translating_ends_on_failure(repo):
    nav = translating_nav(FakeSource(chain(2)), repo, FakeTranslator(failures=[TranslationFailed()]))
    events = []
    nav.on_translating = events.append
    with pytest.raises(TranslationFailed):
        await nav.get(ref(1))
    assert events == [True, False]


async def test_run_waiting_retries_recoverable(repo):
    clock = FakeClock()
    nav = make_nav(FakeSource(chain(1)), repo, clock=clock)
    events = []
    nav.on_waiting = events.append
    tries = []

    async def flaky():
        tries.append(1)
        if len(tries) <= 2:
            raise PageUnreachable()
        return 7

    assert await nav.run_waiting(flaky) == 7
    assert events == [True, False]
    assert len(clock.sleeps) == 2

    failed = []

    async def broken():
        failed.append(1)
        raise TranslationFailed()

    with pytest.raises(TranslationFailed):
        await nav.run_waiting(broken)
    assert failed == [1]
    assert events == [True, False]


async def test_text_document_always_stores_text(repo):
    nav = make_nav(FakeSource(chain(1)), repo, kind=SourceKind.TEXT, store_text=False)
    await nav.get(ref(1))
    stored = repo.get_text("doc1", ref(1).locator)
    assert stored is not None
    assert stored.text == "Texto del capítulo 1."


async def test_no_localize_unchanged(repo):
    nav = make_nav(FakeSource(chain(1)), repo)
    assert not nav.translates
    got = await nav.get(ref(1))
    assert got.translated is False
    assert got.text == "Texto del capítulo 1."


def last_with_text(i: int, body: str, *, nxt: int | None = None):
    from lector.content.segmenter import build_chapter_text
    from lector.models import Chapter
    text, paras, sents = build_chapter_text([(body, None)])
    return Chapter(ref(i), f"Cap {i}", text, paras, sents, ref(nxt) if nxt else None, None, [])


async def test_reload_unchanged_reuses_translation(repo):
    source = FakeSource(chain(1))
    translator = FakeTranslator()
    nav = translating_nav(source, repo, translator, kind=SourceKind.URL)
    events = []
    nav.on_translating = events.append
    last = await nav.get(ref(1))
    assert await nav.next_of(last) is None  # revisa sin traducir de nuevo
    assert len(translator.calls) == 1
    assert events == [True, False]
    # Se publica el capítulo 2: el 1 no cambia, solo su «siguiente».
    source.chapters[ref(1).locator] = chapter(1, nxt=2)
    source.chapters[ref(2).locator] = chapter(2, prev=1)
    nxt = await nav.next_of(last)
    assert nxt.ref == ref(2)
    assert texts_sent(translator) == ["Texto del capítulo 1.", "Texto del capítulo 2."]
    again = await nav.get(ref(1))
    assert again.translated is True
    assert again.text == "TEXTO DEL CAPÍTULO 1."
    assert again.next_ref == ref(2)
    assert last.next_ref is None  # la copia en caché no se modificó en su sitio
    assert len(translator.calls) == 2


async def test_reload_changed_text_translates_again(repo):
    source = FakeSource({ref(1).locator: last_with_text(1, "Primera versión.")})
    translator = FakeTranslator()
    nav = translating_nav(source, repo, translator, kind=SourceKind.URL)
    last = await nav.get(ref(1))
    source.chapters[ref(1).locator] = last_with_text(1, "Versión corregida.", nxt=2)
    source.chapters[ref(2).locator] = chapter(2, prev=1)
    await nav.next_of(last)
    assert texts_sent(translator) == [
        "Primera versión.", "Versión corregida.", "Texto del capítulo 2.",
    ]
    again = await nav.get(ref(1))
    assert again.text == "VERSIÓN CORREGIDA."
    assert again.next_ref == ref(2)
