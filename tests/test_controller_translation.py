"""El controlador lee traducidas las obras marcadas para traducir (marca ya decidida)."""
from __future__ import annotations

import asyncio

from lector.content.segmenter import build_chapter_text
from lector.errors import (
    TRANSLATOR_DOWNLOAD_BROKEN, TRANSLATOR_MISSING, PageUnreachable, TranslationFailed,
)
from lector.models import Chapter, ChapterRef, Document, Position, SourceKind
from lector.services.progress_writer import make_record
from lector.services.reading_controller import SessionState
from tests.controller_rig import (
    STORY_ID, WAIT_S, fake_opener, settle, start_translated, story_chapter, story_document,
    story_ref, story_rig, until,
)
from tests.fakes import FakeSource, FakeTranslationModels, FakeTranslator


def translating_rig(controller_rig, translator=None, models=None, **kwargs):
    return story_rig(
        controller_rig,
        translator=translator or FakeTranslator(),
        translation_models=models or FakeTranslationModels(installed=True),
        **kwargs,
    )


def is_upper(text: str) -> bool:
    return text == text.upper()


async def test_reads_translated_when_flag_on(controller_rig):
    rig = translating_rig(controller_rig)
    await start_translated(rig, story_ref(1).locator)
    await rig.hear(3)

    assert len(rig.events.sentences) == 3
    assert all(is_upper(s[1]) for s in rig.events.sentences)
    assert rig.events.documents[-1][1].translated is True


async def test_continuous_next_chapter_translated(controller_rig):
    rig = translating_rig(controller_rig)
    await start_translated(rig, story_ref(1).locator)
    await rig.hear(12)

    second = [s for s in rig.events.sentences if s[0] == "CAP 2"]
    assert second, rig.events.heard_at
    assert all(is_upper(s[1]) for s in rig.events.sentences)


async def test_go_to_chapter_translated(controller_rig):
    rig = translating_rig(controller_rig)
    await start_translated(rig, story_ref(1).locator)
    await rig.hear(1)

    assert await asyncio.wait_for(rig.ctl.go_to_chapter(STORY_ID, story_ref(3).locator), WAIT_S)
    await rig.hear(1)

    assert rig.events.heard_at[-1] == ("CAP 3", 0)
    assert is_upper(rig.events.sentences[-1][1])
    assert rig.events.documents[-1][1].translated is True


async def test_preview_translated_when_flag_known(controller_rig):
    rig = translating_rig(controller_rig)
    locator = story_ref(1).locator
    await asyncio.wait_for(rig.ctl.open(locator), WAIT_S)
    rig.repos.documents.set_translate(STORY_ID, True)

    _, chapter, _ = await asyncio.wait_for(rig.ctl.open(locator), WAIT_S)

    assert chapter.translated is True
    assert is_upper(chapter.text)
    stored = rig.repos.chapters.get_text(STORY_ID, locator)
    assert stored.text == rig.source.chapters[locator].text  # se guarda el original


async def test_preview_original_when_flag_undecided(controller_rig):
    translator = FakeTranslator()
    rig = translating_rig(controller_rig, translator)
    locator = story_ref(1).locator
    _, chapter, _ = await asyncio.wait_for(rig.ctl.open(locator), WAIT_S)

    assert rig.repos.documents.get_translate(STORY_ID) is None
    assert chapter.translated is False
    assert chapter.text == rig.source.chapters[locator].text
    assert translator.calls == []


async def test_preview_original_when_translation_fails(controller_rig):
    translator = FakeTranslator()
    rig = translating_rig(controller_rig, translator)
    locator = story_ref(1).locator
    await asyncio.wait_for(rig.ctl.open(locator), WAIT_S)
    rig.repos.documents.set_translate(STORY_ID, True)
    translator.failures.append(RuntimeError("roto"))

    _, chapter, _ = await asyncio.wait_for(rig.ctl.open(locator), WAIT_S)

    assert chapter.translated is False
    assert chapter.text == rig.source.chapters[locator].text


async def test_preview_original_when_model_missing(controller_rig):
    translator = FakeTranslator()
    rig = story_rig(controller_rig, translator=translator,
                    translation_models=FakeTranslationModels(installed=False))
    locator = story_ref(1).locator
    await asyncio.wait_for(rig.ctl.open(locator), WAIT_S)
    rig.repos.documents.set_translate(STORY_ID, True)

    _, chapter, _ = await asyncio.wait_for(rig.ctl.open(locator), WAIT_S)

    assert chapter.translated is False
    assert chapter.text == rig.source.chapters[locator].text
    assert translator.calls == []


async def test_preview_original_without_translation_models(controller_rig):
    translator = FakeTranslator()
    rig = story_rig(controller_rig, translator=translator)
    locator = story_ref(1).locator
    await asyncio.wait_for(rig.ctl.open(locator), WAIT_S)
    rig.repos.documents.set_translate(STORY_ID, True)

    _, chapter, _ = await asyncio.wait_for(rig.ctl.open(locator), WAIT_S)

    assert chapter.translated is False
    assert translator.calls == []


async def test_flag_off_reads_original(controller_rig):
    translator = FakeTranslator()
    rig = translating_rig(controller_rig, translator)
    await start_translated(rig, story_ref(1).locator, flag=False)
    await rig.hear(2)

    assert rig.events.sentences[0][1] == "Frase 0 del capítulo 1."
    assert rig.events.documents[-1][1].translated is False
    assert translator.calls == []


async def test_no_translator_ignores_flag(controller_rig):
    rig = story_rig(controller_rig)
    locator = story_ref(1).locator
    await asyncio.wait_for(rig.ctl.open(locator), WAIT_S)
    rig.repos.documents.set_translate(STORY_ID, True)
    _, chapter, _ = await asyncio.wait_for(rig.ctl.open(locator), WAIT_S)
    assert chapter.translated is False

    await rig.play()
    await rig.hear(2)

    assert rig.events.sentences[0][1] == "Frase 0 del capítulo 1."
    assert (await rig.saved()).translated is False


async def test_progress_records_mode(controller_rig):
    rig = translating_rig(controller_rig)
    await start_translated(rig, story_ref(1).locator)
    await rig.hear(2)

    record = await rig.saved()
    assert record.translated is True


def _saved_progress(rig, translated: bool) -> None:
    doc = rig.repos.documents.get(STORY_ID)
    position = Position(2, story_ref(2).locator, 0, 5, 0, None)
    rig.repos.progress.save(make_record(
        doc, position, None, edge_voice="v", piper_voice="p", speed=1.0,
        session_state="paused", translated=translated,
    ))


async def test_resume_restarts_chapter_when_mode_differs(controller_rig):
    rig = translating_rig(controller_rig)
    await asyncio.wait_for(rig.ctl.open(story_ref(1).locator), WAIT_S)
    rig.repos.documents.set_translate(STORY_ID, True)
    _saved_progress(rig, translated=False)

    await rig.play(STORY_ID)
    await rig.hear(1)

    assert rig.events.heard_at[0] == ("CAP 2", 0)
    assert is_upper(rig.events.sentences[0][1])
    await rig.written(lambda r: r.translated and r.position.sentence_index == 0)


async def test_resume_keeps_position_when_mode_matches(controller_rig):
    rig = translating_rig(controller_rig)
    await asyncio.wait_for(rig.ctl.open(story_ref(1).locator), WAIT_S)
    rig.repos.documents.set_translate(STORY_ID, True)
    _saved_progress(rig, translated=True)

    await rig.play(STORY_ID)
    await rig.hear(1)

    assert rig.events.heard_at[0] == ("CAP 2", 6)
    assert is_upper(rig.events.sentences[0][1])


async def test_pause_before_translation_keeps_saved_mode(controller_rig):
    gate = asyncio.Event()
    rig = translating_rig(controller_rig, FakeTranslator(gate=gate))
    await asyncio.wait_for(rig.ctl.open(story_ref(1).locator), WAIT_S)
    rig.repos.documents.set_translate(STORY_ID, True)
    _saved_progress(rig, translated=False)

    await rig.play(STORY_ID)
    await until(lambda: rig.translator.active == 1)  # traduciendo el capítulo 2
    await asyncio.wait_for(rig.ctl.pause(), WAIT_S)

    record = await rig.saved()
    assert record.translated is False  # la posición sigue en el modo en que se guardó
    assert record.position.sentence_index == 5
    assert record.position.chapter_locator == story_ref(2).locator

    gate.set()
    await asyncio.wait_for(rig.ctl.resume(), WAIT_S)
    await rig.hear(2)

    assert rig.events.heard_at[:2] == [("CAP 2", 0), ("CAP 2", 1)]
    record = await rig.saved()
    assert record.translated is True
    assert record.position.sentence_index == 0


# --- locate_page -------------------------------------------------------------------

PDF_ID = "libro"
PDF_LOCATOR = "pages:1-2"


PDF_LOCATOR_2 = "pages:3-4"


def _pdf_chapter(index: int, locator: str, first_page: int, prev=None, nxt=None) -> Chapter:
    p1, p2 = first_page, first_page + 1
    text, paras, sents = build_chapter_text([
        (f"Uno de la {p1}. Dos de la {p1}.", p1),
        (f"Tres de la {p2}. Cuatro de la {p2}.", p2),
    ])
    return Chapter(ChapterRef(index, "Libro", locator), "Libro", text, paras, sents, nxt, prev)


def _pdf_rig(controller_rig, translator, **nav_options):
    ref1, ref2 = ChapterRef(0, "Libro", PDF_LOCATOR), ChapterRef(1, "Libro", PDF_LOCATOR_2)
    chapter = _pdf_chapter(0, PDF_LOCATOR, 1, nxt=ref2)
    second = _pdf_chapter(1, PDF_LOCATOR_2, 3, prev=ref1)
    doc = Document(PDF_ID, SourceKind.PDF, "/no/existe/libro.pdf", "Libro", None, None,
                   None, [ref1, ref2])
    source = FakeSource({PDF_LOCATOR: chapter, PDF_LOCATOR_2: second})
    rig = controller_rig(opener=fake_opener(source, doc), translator=translator,
                         translation_models=FakeTranslationModels(installed=True), **nav_options)
    return rig, chapter


async def test_locate_page_uses_translated_sentences(controller_rig):
    translator = FakeTranslator(fn=lambda p: p + " Extra.")
    rig, original = _pdf_rig(controller_rig, translator)
    await asyncio.wait_for(rig.ctl.open(PDF_LOCATOR), WAIT_S)
    rig.repos.documents.set_translate(PDF_ID, True)

    first_original = next(s for s in original.sentences if s.page == 2)
    assert first_original.index == 2

    pos = await asyncio.wait_for(rig.ctl.locate_page(PDF_ID, 2), WAIT_S)  # vista previa
    assert pos.page == 2
    assert pos.sentence_index == 3  # «Extra.» añade una frase en la página 1

    await rig.play(PDF_ID, pos)
    await rig.hear(1)
    assert rig.events.sentences[0][1] == "Tres de la 2."
    assert rig.events.sentences[0][2] == 3

    pos = await asyncio.wait_for(rig.ctl.locate_page(PDF_ID, 2), WAIT_S)  # en lectura
    assert pos.sentence_index == 3
    pos = await asyncio.wait_for(rig.ctl.locate_page(PDF_ID, 4), WAIT_S)  # otro capítulo
    assert (pos.chapter_locator, pos.sentence_index) == (PDF_LOCATOR_2, 3)


async def test_locate_page_falls_back_to_original_when_translation_fails(controller_rig):
    translator = FakeTranslator(fn=lambda p: p + " Extra.")
    rig, _ = _pdf_rig(controller_rig, translator, prefetch_ahead=0)  # el 2 sin traducir
    await asyncio.wait_for(rig.ctl.open(PDF_LOCATOR), WAIT_S)
    rig.repos.documents.set_translate(PDF_ID, True)

    translator.failures.append(RuntimeError("roto"))  # vista previa
    pos = await asyncio.wait_for(rig.ctl.locate_page(PDF_ID, 2), WAIT_S)
    assert pos.sentence_index == 2  # la del original

    rig.settings.set("continuous", False)  # que la lectura no llegue al capítulo 2
    await rig.play(PDF_ID)
    await rig.hear(1)
    translator.failures.append(RuntimeError("roto"))  # en lectura, capítulo aún no traducido
    pos = await asyncio.wait_for(rig.ctl.locate_page(PDF_ID, 4), WAIT_S)
    assert (pos.chapter_locator, pos.sentence_index) == (PDF_LOCATOR_2, 2)


# --- detección de idioma, descarga del modelo y actividad --------------------------

ENGLISH = [f"She said that it was not the time for them to be there {k}." for k in range(10)]


def _story(*texts: list[str]) -> dict[str, Chapter]:
    last = len(texts)
    chapters = [story_chapter(i, texts=t, last=last) for i, t in enumerate(texts, start=1)]
    return {c.ref.locator: c for c in chapters}


def _content_rig(controller_rig, content: dict[str, Chapter], **kwargs):
    source = FakeSource(content)
    rig = controller_rig(opener=fake_opener(source, story_document(content)), **kwargs)
    rig.source = source
    return rig


def _english_rig(controller_rig, translator=None, models=None, chapters: int = 3):
    return _content_rig(
        controller_rig, _story(*[ENGLISH] * chapters),
        translator=translator or FakeTranslator(),
        translation_models=models or FakeTranslationModels(installed=True),
    )


async def test_detects_english_from_history_without_preview(controller_rig):
    first = _english_rig(controller_rig)
    await asyncio.wait_for(first.ctl.open(story_ref(1).locator), WAIT_S)
    await first.stop()
    await first.close()

    rig = _english_rig(controller_rig)
    assert rig.repos.documents.get_translate(STORY_ID) is None
    await rig.play(STORY_ID)
    await rig.hear(3)

    assert rig.repos.documents.get_translate(STORY_ID) is True
    assert all(is_upper(s[1]) for s in rig.events.sentences)
    assert rig.events.heard_at[0] == ("CAP 1", 0)
    assert (await rig.saved()).translated is True


async def test_detects_spanish_saves_no(controller_rig):
    translator = FakeTranslator()
    rig = translating_rig(controller_rig, translator)
    await rig.start(story_ref(1).locator)
    await rig.hear(2)

    assert rig.repos.documents.get_translate(STORY_ID) is False
    assert translator.calls == []
    assert rig.events.sentences[0][1] == "Frase 0 del capítulo 1."


async def test_separator_only_first_chapter_decides_on_next(controller_rig):
    rig = _content_rig(controller_rig, _story(["***", "* * *"], ENGLISH),
                       translator=FakeTranslator(),
                       translation_models=FakeTranslationModels(installed=True))
    await asyncio.wait_for(rig.ctl.open(story_ref(1).locator), WAIT_S)
    rig.source.gate = asyncio.Event()  # el capítulo 2 aún no llega
    await rig.play(STORY_ID)
    await until(lambda: story_ref(2).locator in rig.source.loads)

    assert rig.repos.documents.get_translate(STORY_ID) is None

    rig.source.gate.set()
    await rig.hear(3)

    assert rig.repos.documents.get_translate(STORY_ID) is True
    assert rig.events.heard_at[0] == ("CAP 2", 0)
    assert all(is_upper(s[1]) for s in rig.events.sentences)


async def test_empty_first_chapter_does_not_decide(controller_rig):
    translator = FakeTranslator()
    rig = _content_rig(controller_rig, _story([""], ["Uno.", "Dos."]),
                       translator=translator,
                       translation_models=FakeTranslationModels(installed=True))
    await rig.start(story_ref(1).locator)
    await rig.hear(2)

    assert rig.events.heard_at == [("Cap 2", 0), ("Cap 2", 1)]
    assert rig.repos.documents.get_translate(STORY_ID) is None
    assert translator.calls == []


async def test_auto_downloads_model_then_reads(controller_rig):
    gate = asyncio.Event()
    models = FakeTranslationModels(installed=False, gate=gate)
    rig = translating_rig(controller_rig, models=models)
    await start_translated(rig, story_ref(1).locator)
    await until(lambda: models.downloads == 1)
    await settle()

    assert rig.ctl.state is SessionState.LOADING
    assert "Descargando el traductor… 50 %" in rig.events.activities
    assert rig.events.sentences == []

    gate.set()
    await rig.hear(2)

    assert models.downloads == 1
    assert all(is_upper(s[1]) for s in rig.events.sentences)
    assert rig.events.activities[-1] == ""


async def test_download_offline_waits_then_resumes(controller_rig):
    models = FakeTranslationModels(installed=False,
                                   failures=[PageUnreachable(), PageUnreachable()])
    rig = translating_rig(controller_rig, models=models)
    await start_translated(rig, story_ref(1).locator)
    await rig.hear(2)

    assert SessionState.WAITING_NETWORK in rig.events.states
    assert models.downloads == 3
    assert rig.events.sentences
    assert all(is_upper(s[1]) for s in rig.events.sentences)


class _CutAt99Models(FakeTranslationModels):
    """La primera descarga llega al 99 % y se corta."""

    async def download(self, progress=None) -> None:
        if self.downloads == 0:
            self.downloads += 1
            if progress:
                progress(0.99)
            raise PageUnreachable()
        await super().download(progress)


async def test_download_cut_at_99_retries_and_reads(controller_rig):
    models = _CutAt99Models(installed=False)
    rig = translating_rig(controller_rig, models=models)
    await start_translated(rig, story_ref(1).locator)
    await rig.hear(2)

    assert models.downloads == 2
    assert "Descargando el traductor… 99 %" in rig.events.activities
    assert SessionState.WAITING_NETWORK in rig.events.states
    assert all(is_upper(s[1]) for s in rig.events.sentences)


async def test_stop_during_download_cancels(controller_rig):
    gate = asyncio.Event()
    models = FakeTranslationModels(installed=False, gate=gate)
    rig = translating_rig(controller_rig, models=models)
    await start_translated(rig, story_ref(1).locator)
    await until(lambda: models.downloads == 1)

    await rig.stop()
    await settle()

    assert rig.ctl.state is SessionState.STOPPED
    assert rig.producers() == 0
    assert rig.events.sentences == []
    assert rig.events.activities[-1] == ""


async def test_translating_activity_on_first_chapter(controller_rig):
    gate = asyncio.Event()
    translator = FakeTranslator(gate=gate)
    rig = translating_rig(controller_rig, translator)
    await start_translated(rig, story_ref(1).locator)
    await until(lambda: translator.active == 1)
    await settle()

    assert rig.ctl.state is SessionState.LOADING
    assert rig.events.activities[-1] == "Traduciendo…"

    gate.set()
    await until(lambda: rig.ctl.state is SessionState.READING)
    await until(lambda: rig.events.activities[-1] == "")


async def test_leer_returns_immediately(controller_rig):
    gate = asyncio.Event()
    models = FakeTranslationModels(installed=False, gate=gate)
    rig = translating_rig(controller_rig, models=models)
    doc, _, _ = await asyncio.wait_for(rig.ctl.open(story_ref(1).locator), WAIT_S)
    rig.repos.documents.set_translate(doc.doc_id, True)

    await rig.play(doc.doc_id)  # falla por tiempo si espera a la descarga

    await until(lambda: models.downloads == 1)
    assert not gate.is_set()
    assert rig.ctl.state is SessionState.LOADING


def _english_pdf_rig(controller_rig, translator):
    text, paras, sents = build_chapter_text([
        ("She said that it was not the time. They had been there for them.", 1),
        ("He was in the house with his dog. It was very late at night.", 2),
    ])
    ref = ChapterRef(0, "Libro", PDF_LOCATOR)
    chapter = Chapter(ref, "Libro", text, paras, sents, None, None)
    doc = Document(PDF_ID, SourceKind.PDF, "/no/existe/libro.pdf", "Libro", None, None,
                   None, [ref])
    return controller_rig(opener=fake_opener(FakeSource({PDF_LOCATOR: chapter}), doc),
                          translator=translator,
                          translation_models=FakeTranslationModels(installed=True))


async def test_detected_start_page_maps_to_translated_sentence(controller_rig):
    rig = _english_pdf_rig(controller_rig, FakeTranslator(fn=lambda p: p.upper() + " EXTRA."))
    await asyncio.wait_for(rig.ctl.open(PDF_LOCATOR), WAIT_S)
    pos = await asyncio.wait_for(rig.ctl.locate_page(PDF_ID, 2), WAIT_S)
    assert pos.sentence_index == 2  # contada en el original (marca sin decidir)

    await rig.play(PDF_ID, pos)
    await rig.hear(1)

    assert rig.repos.documents.get_translate(PDF_ID) is True
    assert rig.events.sentences[0][1] == "HE WAS IN THE HOUSE WITH HIS DOG."
    assert rig.events.sentences[0][2] == 3
    record = await rig.saved(PDF_ID)
    assert record.translated is True


async def test_short_english_first_chapter_leans_english(controller_rig):
    rig = _content_rig(controller_rig, _story(["Prologue.", "The night was cold."], ENGLISH),
                       translator=FakeTranslator(),
                       translation_models=FakeTranslationModels(installed=True))
    await rig.start(story_ref(1).locator)
    await rig.hear(2)

    assert rig.repos.documents.get_translate(STORY_ID) is True
    assert rig.events.sentences[0][1] == "PROLOGUE."
    assert all(is_upper(s[1]) for s in rig.events.sentences)


async def test_names_only_first_chapter_stays_undecided(controller_rig):
    translator = FakeTranslator()
    rig = _content_rig(controller_rig, _story(["Chapter 1 — Arthur"], ENGLISH),
                       translator=translator,
                       translation_models=FakeTranslationModels(installed=True))
    await asyncio.wait_for(rig.ctl.open(story_ref(1).locator), WAIT_S)
    rig.source.gate = asyncio.Event()  # el capítulo 2 aún no llega
    await rig.play(STORY_ID)
    await rig.hear(1)
    await until(lambda: story_ref(2).locator in rig.source.loads)

    assert rig.events.sentences[0][1] == "Chapter 1 — Arthur"  # tal cual
    assert rig.repos.documents.get_translate(STORY_ID) is None
    assert translator.calls == []

    rig.source.gate.set()
    await rig.hear(2)

    assert rig.repos.documents.get_translate(STORY_ID) is True
    assert rig.events.heard_at[1] == ("CAP 2", 0)
    assert all(is_upper(s[1]) for s in rig.events.sentences[1:])


# --- fallo de traducción: pausa con aviso ------------------------------------------


def _breakable(chapter: int | None = None, message: str | None = None):
    """`fn` que falla mientras `broken["on"]`: solo con los textos del capítulo
    `chapter` (todos si es None)."""
    broken = {"on": True}

    def fn(text: str) -> str:
        hit = chapter is None or f"capítulo {chapter}" in text or text == f"Cap {chapter}"
        if broken["on"] and hit:
            raise TranslationFailed(message)
        return text.upper()

    return fn, broken


async def test_translation_failure_pauses_with_notice(controller_rig):
    translator = FakeTranslator(failures=[TranslationFailed()])
    rig = translating_rig(controller_rig, translator)
    await start_translated(rig, story_ref(1).locator)
    await until(lambda: rig.events.notices)
    await settle()

    assert rig.ctl.state is SessionState.PAUSED
    assert ("warn", TranslationFailed.user_message) in rig.events.notices
    assert SessionState.WAITING_NETWORK not in rig.events.states
    assert len(translator.calls) == 1
    assert rig.events.sentences == []


async def test_resume_retries_translation(controller_rig):
    translator = FakeTranslator(failures=[TranslationFailed()])
    rig = translating_rig(controller_rig, translator)
    await start_translated(rig, story_ref(1).locator)
    await until(lambda: rig.ctl.state is SessionState.PAUSED and rig.events.notices)
    shown = len(rig.events.documents)

    await asyncio.wait_for(rig.ctl.resume(), WAIT_S)
    await rig.hear(1)

    assert rig.events.heard_at == [("CAP 1", 0)]
    assert is_upper(rig.events.sentences[0][1])
    assert rig.events.documents[shown:]
    assert rig.events.documents[-1][1].ref.locator == story_ref(1).locator
    assert rig.events.documents[-1][1].translated is True


async def test_failure_on_next_chapter_holds_after_queue(controller_rig):
    fn, broken = _breakable(chapter=2)
    rig = translating_rig(controller_rig, FakeTranslator(fn=fn))
    await start_translated(rig, story_ref(1).locator)
    await rig.hear(10)
    await until(lambda: rig.ctl.state is SessionState.PAUSED)

    assert rig.events.heard_at == [("CAP 1", k) for k in range(10)]
    assert ("warn", TranslationFailed.user_message) in rig.events.notices
    assert SessionState.WAITING_NETWORK not in rig.events.states

    broken["on"] = False
    await asyncio.wait_for(rig.ctl.resume(), WAIT_S)
    await rig.hear(1)

    assert rig.events.heard_at[10:] == [("CAP 2", 0)]
    assert all(is_upper(s[1]) for s in rig.events.sentences)


async def test_model_deleted_mid_session(controller_rig):
    fn, broken = _breakable(message=TRANSLATOR_MISSING)
    broken["on"] = False
    models = FakeTranslationModels(installed=True)
    rig = translating_rig(controller_rig, FakeTranslator(fn=fn), models)
    await asyncio.wait_for(rig.ctl.open(story_ref(1).locator), WAIT_S)
    rig.source.gate = asyncio.Event()  # el capítulo 2 aún no llega (ni traducido)
    await start_translated(rig, story_ref(1).locator)
    await rig.hear(2)
    models.installed = False  # alguien borró el modelo mientras se leía
    broken["on"] = True
    rig.source.gate.set()
    await rig.hear(8)
    await until(lambda: rig.ctl.state is SessionState.PAUSED)

    assert ("warn", TRANSLATOR_MISSING) in rig.events.notices
    assert models.downloads == 0

    broken["on"] = False
    await asyncio.wait_for(rig.ctl.resume(), WAIT_S)
    await rig.hear(1)

    assert models.downloads == 1
    assert rig.events.heard_at[10:] == [("CAP 2", 0)]
    assert all(is_upper(s[1]) for s in rig.events.sentences)


async def test_broken_download_holds(controller_rig):
    models = FakeTranslationModels(installed=False,
                                   failures=[TranslationFailed(TRANSLATOR_DOWNLOAD_BROKEN)])
    rig = translating_rig(controller_rig, models=models)
    await start_translated(rig, story_ref(1).locator)
    await until(lambda: rig.ctl.state is SessionState.PAUSED and rig.events.notices)

    assert ("warn", TRANSLATOR_DOWNLOAD_BROKEN) in rig.events.notices
    assert SessionState.WAITING_NETWORK not in rig.events.states
    assert models.downloads == 1
    assert rig.events.sentences == []

    await asyncio.wait_for(rig.ctl.resume(), WAIT_S)
    await rig.hear(2)

    assert models.downloads == 2
    assert rig.events.heard_at == [("CAP 1", 0), ("CAP 1", 1)]
    assert all(is_upper(s[1]) for s in rig.events.sentences)


async def test_resume_after_first_failure_keeps_start_page(controller_rig):
    # Cubre la condición `_shown_locator` de _relaunch_held: se relanza _last_launch.
    translator = FakeTranslator(fn=lambda p: p.upper() + " EXTRA.",
                                failures=[TranslationFailed()])
    rig = _english_pdf_rig(controller_rig, translator)
    await asyncio.wait_for(rig.ctl.open(PDF_LOCATOR), WAIT_S)
    pos = await asyncio.wait_for(rig.ctl.locate_page(PDF_ID, 2), WAIT_S)
    await rig.play(PDF_ID, pos)
    await until(lambda: rig.ctl.state is SessionState.PAUSED and rig.events.notices)

    await asyncio.wait_for(rig.ctl.resume(), WAIT_S)
    await rig.hear(1)

    assert rig.events.sentences[0][1] == "HE WAS IN THE HOUSE WITH HIS DOG."  # la página 2
    record = await rig.saved(PDF_ID)
    assert (record.position.page, record.translated) == (2, True)


async def test_resume_after_decide_failure_continues_with_next_chapter(controller_rig):
    models = FakeTranslationModels(
        installed=False, failures=[TranslationFailed(TRANSLATOR_DOWNLOAD_BROKEN)])
    rig = _content_rig(controller_rig, _story(["Chapter 1 — Arthur"], ENGLISH),
                       translator=FakeTranslator(), translation_models=models)
    await rig.start(story_ref(1).locator)
    await rig.hear(1)
    await until(lambda: rig.ctl.state is SessionState.PAUSED and rig.events.notices)
    assert ("warn", TRANSLATOR_DOWNLOAD_BROKEN) in rig.events.notices

    await asyncio.wait_for(rig.ctl.resume(), WAIT_S)
    await rig.hear(1)

    assert rig.events.heard_at == [("Cap 1", 0), ("CAP 2", 0)]
    assert models.downloads == 2
    record = await rig.saved()
    assert record.position.chapter_locator == story_ref(2).locator
    assert record.translated is True


# --- cambiar la marca a mitad de lectura ---------------------------------------------


async def test_toggle_off_restarts_chapter_in_original(controller_rig):
    rig = translating_rig(controller_rig)
    await start_translated(rig, story_ref(1).locator)
    await rig.hear(4)
    assert rig.events.heard_at[-1] == ("CAP 1", 3)

    await asyncio.wait_for(rig.ctl.set_translate(STORY_ID, False), WAIT_S)
    await rig.hear(1)

    assert rig.events.heard_at[-1] == ("Cap 1", 0)
    assert rig.events.sentences[-1][1] == "Frase 0 del capítulo 1."
    assert rig.repos.documents.get_translate(STORY_ID) is False
    assert rig.events.documents[-1][1].translated is False


async def test_toggle_on_restarts_chapter_translated(controller_rig):
    rig = translating_rig(controller_rig)
    await start_translated(rig, story_ref(1).locator, flag=False)
    await rig.hear(4)
    assert rig.events.heard_at[-1] == ("Cap 1", 3)

    await asyncio.wait_for(rig.ctl.set_translate(STORY_ID, True), WAIT_S)
    await rig.hear(1)

    assert rig.events.heard_at[-1] == ("CAP 1", 0)
    assert rig.events.sentences[-1][1] == "FRASE 0 DEL CAPÍTULO 1."
    assert rig.repos.documents.get_translate(STORY_ID) is True
    assert rig.events.documents[-1][1].translated is True


async def test_toggle_while_prefetch_translating(controller_rig):
    translator = FakeTranslator()
    rig = translating_rig(controller_rig, translator)
    await asyncio.wait_for(rig.ctl.open(story_ref(1).locator), WAIT_S)
    rig.source.gate = asyncio.Event()  # el capítulo 2 aún no llega
    await start_translated(rig, story_ref(1).locator)
    await rig.hear(1)
    assert is_upper(rig.events.sentences[-1][1])
    translator.gate = asyncio.Event()
    rig.source.gate.set()  # la precarga del 2 llega y se queda traduciendo
    await until(lambda: translator.active == 1)
    heard = len(rig.events.sentences)

    await asyncio.wait_for(rig.ctl.set_translate(STORY_ID, False), WAIT_S)
    translator.gate.set()
    await rig.hear(11)

    after = rig.events.heard_at[heard:]
    assert after == [("Cap 1", k) for k in range(10)] + [("Cap 2", 0)]
    assert not any(is_upper(s[1]) for s in rig.events.sentences[heard:])
    assert translator.max_active == 1
    assert translator.active == 0


async def test_toggle_while_paused_stays_paused(controller_rig):
    rig = translating_rig(controller_rig)
    await start_translated(rig, story_ref(1).locator)
    await rig.hear(3)
    await asyncio.wait_for(rig.ctl.pause(), WAIT_S)

    await asyncio.wait_for(rig.ctl.set_translate(STORY_ID, False), WAIT_S)
    await settle()

    assert rig.ctl.state is SessionState.PAUSED
    await asyncio.wait_for(rig.ctl.resume(), WAIT_S)
    await rig.hear(1)
    assert rig.events.heard_at[-1] == ("Cap 1", 0)
    assert rig.events.sentences[-1][1] == "Frase 0 del capítulo 1."


async def test_toggle_without_session_only_saves(controller_rig):
    translator = FakeTranslator()
    rig = translating_rig(controller_rig, translator)
    await asyncio.wait_for(rig.ctl.open(story_ref(1).locator), WAIT_S)

    await asyncio.wait_for(rig.ctl.set_translate(STORY_ID, True), WAIT_S)
    await settle()

    assert rig.repos.documents.get_translate(STORY_ID) is True
    assert rig.producers() == 0
    assert rig.events.sentences == []
    assert translator.calls == []


async def test_toggle_saves_mode_in_progress(controller_rig):
    rig = translating_rig(controller_rig)
    await start_translated(rig, story_ref(1).locator)
    await rig.hear(4)
    assert (await rig.saved()).translated is True

    await asyncio.wait_for(rig.ctl.set_translate(STORY_ID, False), WAIT_S)

    await rig.written(lambda r: r.translated is False and r.position.sentence_index == -1
                      and r.position.chapter_locator == story_ref(1).locator)


async def test_toggle_after_next_chapter_failure_continues_with_next(controller_rig):
    fn, _ = _breakable(chapter=2)
    rig = translating_rig(controller_rig, FakeTranslator(fn=fn))
    await start_translated(rig, story_ref(1).locator)
    await rig.hear(10)
    await until(lambda: rig.ctl.state is SessionState.PAUSED and rig.events.notices)

    await asyncio.wait_for(rig.ctl.set_translate(STORY_ID, False), WAIT_S)
    await settle()
    assert rig.ctl.state is SessionState.PAUSED
    record = await rig.saved()
    assert record.position.chapter_locator == story_ref(1).locator
    assert record.position.sentence_index == 9  # el capítulo 1 sigue terminado

    await asyncio.wait_for(rig.ctl.resume(), WAIT_S)
    await rig.hear(1)

    assert rig.events.heard_at[10:] == [("Cap 2", 0)]
    assert rig.events.sentences[-1][1] == "Frase 0 del capítulo 2."
    await rig.written(lambda r: r.position.chapter_locator == story_ref(2).locator
                      and r.translated is False)


async def test_toggle_save_before_load_keeps_old_mode(controller_rig):
    translator = FakeTranslator()
    rig = translating_rig(controller_rig, translator)
    await start_translated(rig, story_ref(1).locator, flag=False)
    await rig.hear(4)
    translator.gate = asyncio.Event()  # el capítulo en el modo nuevo aún no está listo

    await asyncio.wait_for(rig.ctl.set_translate(STORY_ID, True), WAIT_S)
    await until(lambda: translator.active == 1)
    record = await rig.saved()
    assert (record.translated, record.position.sentence_index) == (False, 3)

    translator.gate.set()
    await rig.written(lambda r: r.translated is True and r.position.sentence_index == -1)


# --- revisión final ----------------------------------------------------------------


async def test_choose_next_keeps_stored_original(controller_rig):
    rig = translating_rig(controller_rig)
    await start_translated(rig, story_ref(1).locator)
    await rig.hear(1)

    await asyncio.wait_for(rig.ctl.choose_next(story_ref(3)), WAIT_S)
    await rig.hear(1)

    assert rig.events.heard_at[-1] == ("CAP 3", 0)
    stored = rig.repos.chapters.get_text(STORY_ID, story_ref(1).locator)
    assert stored.text == rig.source.chapters[story_ref(1).locator].text
    assert stored.title == "Cap 1"
    assert stored.next_ref.locator == story_ref(3).locator


async def test_manual_jump_downloads_missing_model(controller_rig):
    models = FakeTranslationModels(installed=True)

    def fn(text: str) -> str:
        if not models.installed:
            raise TranslationFailed(TRANSLATOR_MISSING)
        return text.upper()

    rig = translating_rig(controller_rig, FakeTranslator(fn=fn), models)
    rig.settings.set("continuous", False)  # solo el salto busca el capítulo 2
    await asyncio.wait_for(rig.ctl.open(story_ref(1).locator), WAIT_S)
    rig.source.gate = asyncio.Event()  # la precarga del 2 aún no llega (ni traducida)
    await start_translated(rig, story_ref(1).locator)
    await rig.hear(1)
    models.installed = False  # alguien borró el modelo mientras se leía

    jump = asyncio.create_task(rig.ctl.next_chapter())
    await until(lambda: models.downloads == 1)
    rig.source.gate.set()
    await asyncio.wait_for(jump, WAIT_S)
    await rig.hear(1)

    assert rig.events.heard_at[-1] == ("CAP 2", 0)
    assert ("warn", TRANSLATOR_MISSING) not in rig.events.notices


async def test_manual_jump_translation_failure_holds_and_resume_retries(controller_rig):
    fn, broken = _breakable(chapter=2)
    rig = translating_rig(controller_rig, FakeTranslator(fn=fn))
    await start_translated(rig, story_ref(1).locator)
    await rig.hear(1)

    await asyncio.wait_for(rig.ctl.next_chapter(), WAIT_S)
    await settle()

    assert rig.ctl.state is SessionState.PAUSED
    assert ("warn", TranslationFailed.user_message) in rig.events.notices
    record = await rig.saved()
    assert record.position.chapter_locator == story_ref(1).locator

    broken["on"] = False
    await asyncio.wait_for(rig.ctl.resume(), WAIT_S)
    await rig.hear(1)

    assert rig.events.heard_at[-1] == ("CAP 2", 0)
    assert is_upper(rig.events.sentences[-1][1])


async def test_go_to_chapter_translation_failure_holds(controller_rig):
    fn, broken = _breakable(chapter=3)
    rig = translating_rig(controller_rig, FakeTranslator(fn=fn))
    await start_translated(rig, story_ref(1).locator)
    await rig.hear(1)

    assert not await asyncio.wait_for(
        rig.ctl.go_to_chapter(STORY_ID, story_ref(3).locator), WAIT_S)
    await settle()
    assert rig.ctl.state is SessionState.PAUSED

    broken["on"] = False
    await asyncio.wait_for(rig.ctl.resume(), WAIT_S)
    await rig.hear(1)
    assert rig.events.heard_at[-1] == ("CAP 3", 0)


async def test_preview_translation_shows_activity(controller_rig):
    gate = asyncio.Event()
    translator = FakeTranslator()
    rig = translating_rig(controller_rig, translator)
    locator = story_ref(1).locator
    await asyncio.wait_for(rig.ctl.open(locator), WAIT_S)
    rig.repos.documents.set_translate(STORY_ID, True)
    translator.gate = gate

    opening = asyncio.create_task(rig.ctl.open(locator))
    await until(lambda: translator.active == 1)
    assert rig.events.activities[-1] == "Traduciendo…"

    gate.set()
    await asyncio.wait_for(opening, WAIT_S)
    assert rig.events.activities[-1] == ""


async def test_preview_translation_failure_clears_activity(controller_rig):
    translator = FakeTranslator(failures=[RuntimeError("roto")])
    rig = translating_rig(controller_rig, translator)
    locator = story_ref(1).locator
    await asyncio.wait_for(rig.ctl.open(locator), WAIT_S)
    rig.repos.documents.set_translate(STORY_ID, True)

    await asyncio.wait_for(rig.ctl.open(locator), WAIT_S)
    assert "Traduciendo…" in rig.events.activities
    assert rig.events.activities[-1] == ""


async def test_user_choice_beats_in_flight_detection(controller_rig):
    import threading
    rig = _english_rig(controller_rig)
    await asyncio.wait_for(rig.ctl.open(story_ref(1).locator), WAIT_S)
    real = rig.repos.documents.set_translate
    released = threading.Event()
    detecting = threading.Event()

    def gated(doc_id, value):
        if value is True and not released.is_set():  # la escritura de la detección
            detecting.set()
            released.wait(WAIT_S)
        real(doc_id, value)

    rig.repos.documents.set_translate = gated
    await rig.play(STORY_ID)
    await until(detecting.is_set)

    choice = asyncio.create_task(rig.ctl.set_translate(STORY_ID, False))
    await asyncio.sleep(0.05)
    released.set()
    await asyncio.wait_for(choice, WAIT_S)
    await settle()

    assert rig.repos.documents.get_translate(STORY_ID) is False
