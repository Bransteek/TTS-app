import asyncio

from lector.content.segmenter import build_chapter_text
from lector.models import Chapter, ChapterRef
from lector.translate.localize import localize
from tests.fakes import FakeTranslator


def make_chapter(pages=(None, None)):
    texts = [f"Hello world number {i}. Second one here." for i in range(len(pages))]
    text, paras, sents = build_chapter_text(list(zip(texts, pages)))
    ref = ChapterRef(index=1, title="Chapter One", locator="http://x/1")
    return Chapter(
        ref=ref,
        title="Chapter One",
        text=text,
        paragraphs=paras,
        sentences=sents,
        next_ref=ChapterRef(2, "Next", "http://x/2"),
        prev_ref=ChapterRef(0, "Prev", "http://x/0"),
        next_candidates=[ChapterRef(3, "Alt", "http://x/3")],
    )


def run(ch, tr):
    return asyncio.run(localize(ch, tr))


def test_localize_rebuilds_offsets():
    out = run(make_chapter(), FakeTranslator())
    assert out.text == out.text.upper()
    assert out.translated is True
    assert out.sentences
    for s in out.sentences:
        assert out.text[s.start:s.end] == s.text


def test_localize_keeps_navigation():
    ch = make_chapter()
    out = run(ch, FakeTranslator())
    assert out.ref == ch.ref and out.ref.title == "Chapter One"
    assert out.next_ref == ch.next_ref and out.prev_ref == ch.prev_ref
    assert out.next_candidates == ch.next_candidates
    assert out.next_candidates is not ch.next_candidates
    assert out.title == "CHAPTER ONE"


def test_localize_keeps_pages():
    out = run(make_chapter((3, 3, 4)), FakeTranslator())
    assert [p.page for p in out.paragraphs] == [3, 3, 4]
    for s in out.sentences:
        assert s.page == out.paragraphs[s.paragraph_index].page


def test_localize_single_call():
    ch = make_chapter()
    tr = FakeTranslator()
    run(ch, tr)
    assert len(tr.calls) == 1
    assert tr.calls[0][-1] == "Chapter One"


def test_localize_empty_chapter():
    ch = make_chapter(())
    out = run(ch, FakeTranslator())
    assert out.paragraphs == [] and out.sentences == []
    assert out.translated is True


def test_localize_drops_empty_translations_keeps_pages():
    ch = make_chapter((1, 2, 3))
    second = ch.paragraphs[1].text
    out = run(ch, FakeTranslator(fn=lambda t: "" if t == second else t.upper()))
    assert len(out.paragraphs) == 2
    assert [p.page for p in out.paragraphs] == [1, 3]


def test_localize_does_not_mutate_input():
    ch = make_chapter()
    before = ch.text
    run(ch, FakeTranslator())
    assert ch.translated is False
    assert ch.text == before
