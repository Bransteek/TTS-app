"""El controlador lee traducidas las obras marcadas para traducir (marca ya decidida)."""
from __future__ import annotations

import asyncio

from lector.content.segmenter import build_chapter_text
from lector.models import Chapter, ChapterRef, Document, Position, SourceKind
from lector.services.progress_writer import make_record
from tests.controller_rig import (
    STORY_ID, WAIT_S, fake_opener, start_translated, story_ref, story_rig, until,
)
from tests.fakes import FakeSource, FakeTranslationModels, FakeTranslator


def translating_rig(controller_rig, translator=None, **kwargs):
    return story_rig(
        controller_rig,
        translator=translator or FakeTranslator(),
        translation_models=FakeTranslationModels(installed=True),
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
