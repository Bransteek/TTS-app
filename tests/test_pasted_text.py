"""Texto pegado: documento de un capítulo, guardado siempre y leído sin abrir fuentes."""
from __future__ import annotations

import asyncio

import pytest

from lector.content.pasted_text import PASTED_TITLE_MAX, make_pasted_document
from lector.errors import NoExtractableText
from lector.services.reading_controller import CHAPTER_FINISHED, SessionState
from tests.controller_rig import WAIT_S, until
from tests.fakes import FakeTranslationModels, FakeTranslator

ENGLISH = " ".join(f"She said that it was not the time for them to be there {k}." for k in range(3))


def test_pasted_document_identity():
    a, _ = make_pasted_document("Hola mundo.")
    b, _ = make_pasted_document("Hola mundo.")
    assert a.doc_id == b.doc_id
    assert len(a.doc_id) == 16 and int(a.doc_id, 16) >= 0
    assert a.origin == f"text:{a.doc_id}"
    long_doc, _ = make_pasted_document("x" * 100 + "\nresto")
    assert len(long_doc.title) == PASTED_TITLE_MAX + 1
    assert long_doc.title.endswith("…")


def test_pasted_text_strips_invisible():
    _, chapter = make_pasted_document("Hola​ mundo﻿")
    assert [p.text for p in chapter.paragraphs] == ["Hola mundo"]


def test_paragraph_per_line():
    _, chapter = make_pasted_document("Uno.\n\nDos.\nTres.")
    assert len(chapter.paragraphs) == 3


def test_empty_paste_raises():
    with pytest.raises(NoExtractableText):
        make_pasted_document("  \n​\n")


def _no_open_rig(controller_rig, **kwargs):
    opens = []

    async def opener(locator, fetcher, **kw):
        opens.append(locator)
        raise AssertionError("no debe abrirse ninguna fuente")

    rig = controller_rig(opener=opener, **kwargs)
    rig.opens = opens
    return rig


async def test_open_text_stores_even_with_store_text_off(controller_rig):
    rig = _no_open_rig(controller_rig)
    await asyncio.wait_for(rig.ctl.set_store_text(False), WAIT_S)
    doc, chapter, _ = await asyncio.wait_for(rig.ctl.open_text("Uno. Dos.\nTres."), WAIT_S)
    await rig.play(doc.doc_id)
    await rig.hear(1)

    assert rig.repos.chapters.get_text(doc.doc_id, chapter.ref.locator) is not None


async def test_pasted_text_survives_privacy_purge(controller_rig, tmp_path):
    db = tmp_path / "shared.db"
    first = _no_open_rig(controller_rig, db_path=db)
    doc, _, _ = await asyncio.wait_for(first.ctl.open_text("Uno. Dos.\nTres."), WAIT_S)
    await asyncio.to_thread(first.repos.chapters.purge_all_text)
    await first.stop()
    await first.close()

    rig = _no_open_rig(controller_rig, db_path=db)
    await rig.play(doc.doc_id)
    await rig.hear(1)

    assert rig.events.sentences[0][1] == "Uno."
    assert rig.opens == []


async def test_pasted_english_is_translated(controller_rig):
    rig = _no_open_rig(
        controller_rig, translator=FakeTranslator(),
        translation_models=FakeTranslationModels(installed=True),
    )
    doc, _, _ = await asyncio.wait_for(rig.ctl.open_text(ENGLISH), WAIT_S)
    await rig.play(doc.doc_id)
    await rig.hear(2)

    assert all(s[1] == s[1].upper() for s in rig.events.sentences)
    assert rig.repos.documents.get_translate(doc.doc_id) is True


async def test_pasted_text_ends_with_chapter_finished(controller_rig):
    rig = _no_open_rig(controller_rig)
    doc, _, _ = await asyncio.wait_for(rig.ctl.open_text("Uno.\nDos."), WAIT_S)
    await rig.play(doc.doc_id)
    await rig.hear(2)
    await until(lambda: rig.ctl.state is SessionState.COMPLETED)

    assert ("info", CHAPTER_FINISHED) in rig.events.notices
    assert CHAPTER_FINISHED == "Terminó el capítulo."
