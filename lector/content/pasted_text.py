"""Texto pegado por el usuario: un documento de un solo capítulo, guardado siempre en local."""
from __future__ import annotations

import asyncio
import hashlib

from lector.content.segmenter import build_chapter_text
from lector.errors import NoExtractableText
from lector.models import Chapter, ChapterRef, Document, SourceKind
from lector.persistence.repositories import ChapterRepo
from lector.translate.text import strip_format_chars

TEXT_LOCATOR_PREFIX = "text:"
PASTED_TITLE_MAX = 80


def make_pasted_document(text: str) -> tuple[Document, Chapter]:
    clean = strip_format_chars(text).replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.strip() for line in clean.split("\n")]
    lines = [line for line in lines if line]
    if not lines:
        raise NoExtractableText()
    doc_id = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]
    locator = f"{TEXT_LOCATOR_PREFIX}{doc_id}"
    title = lines[0]
    if len(title) > PASTED_TITLE_MAX:
        title = title[:PASTED_TITLE_MAX] + "…"
    body, paragraphs, sentences = build_chapter_text([(line, None) for line in lines])
    ref = ChapterRef(0, title, locator)
    doc = Document(doc_id, SourceKind.TEXT, locator, title, None, None, None, [ref])
    chapter = Chapter(ref, title, body, paragraphs, sentences, None, None)
    return doc, chapter


class PastedTextSource:
    def __init__(self, document: Document, chapters: ChapterRepo, chapter: Chapter | None = None):
        self._doc = document
        self._chapters = chapters
        self._chapter = chapter

    async def open(self, locator: str, prefetched_html: str | None = None):
        raise NotImplementedError("El texto pegado no se abre desde un localizador")

    async def load_chapter(self, ref: ChapterRef) -> Chapter:
        if self._chapter is not None and self._chapter.ref.locator == ref.locator:
            return self._chapter
        stored = await asyncio.to_thread(self._chapters.get_text, self._doc.doc_id, ref.locator)
        if stored is None:
            raise NoExtractableText()
        return stored

    async def list_chapters(self) -> list[ChapterRef]:
        return self._doc.chapters
