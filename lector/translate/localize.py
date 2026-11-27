"""Reconstruye un capítulo con su texto traducido, conservando páginas y navegación."""
from __future__ import annotations

from ..content.segmenter import build_chapter_text
from ..models import Chapter
from .engine import Translator


async def localize(chapter: Chapter, translator: Translator) -> Chapter:
    """Devuelve un capítulo nuevo traducido; no modifica el de entrada."""
    texts = [p.text for p in chapter.paragraphs]
    out = await translator.translate_paragraphs(texts + [chapter.title])
    translated_title = out[-1].strip() if out else ""
    text, paragraphs, sentences = build_chapter_text(
        [(t, p.page) for t, p in zip(out[:-1], chapter.paragraphs)]
    )
    return Chapter(
        ref=chapter.ref,
        title=translated_title or chapter.title,
        text=text,
        paragraphs=paragraphs,
        sentences=sentences,
        next_ref=chapter.next_ref,
        prev_ref=chapter.prev_ref,
        next_candidates=list(chapter.next_candidates),
        translated=True,
    )
