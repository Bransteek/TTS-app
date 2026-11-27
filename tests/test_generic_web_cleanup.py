"""Limpieza del adaptador genérico: ruido, invisibles, noscript, botones repetidos y título."""
import configparser
import logging

import pytest

from lector.content import generic_web
from lector.content.generic_web import (
    GenericWebSource,
    find_next_candidates,
    find_prev_candidates,
    work_title_from_page_title,
)
from tests.test_chapter_navigation import HOST, PAGE_URL, PREFIX, make_source, page, read

BODY = (
    "<p>The rain fell on the old harbour while Elena walked the docks looking for the captain.</p>"
    "<p>Nobody wanted to talk to her that night, and the sailors turned their backs on her.</p>"
    "<p>He said next, then left the tavern without paying for the wine he had ordered.</p>"
)


def chapter_page(article: str, title: str = "Chapter 5 - The Novel | Example", extra: str = "") -> str:
    return (
        f"<!doctype html><html><head><title>{title}</title></head><body>{extra}"
        f"<article>{article}</article></body></html>"
    )


async def parse(html: str):
    fetcher, source = await make_source({PAGE_URL: html})
    try:
        return await source.open(PAGE_URL)
    finally:
        await fetcher.aclose()


# --- Líneas de ruido -------------------------------------------------------------------

@pytest.mark.parametrize(
    "noise",
    [
        "Ch. 1 / 430Ch. 111 / 430",
        "3,057 words",
        "4,976 views",
        "Report Issue Like888",
        "Next Chapter",
        "Prev",
        "First",
        "Last",
    ],
)
async def test_noise_lines_are_dropped(noise):
    _, chapter = await parse(chapter_page(f"<p>{noise}</p>{BODY}"))
    assert all(p.text != noise for p in chapter.paragraphs)
    assert len(chapter.paragraphs) == 3


async def test_noise_rule_keeps_sentences_that_mention_next():
    _, chapter = await parse(chapter_page(BODY))
    assert chapter.paragraphs[2].text.startswith("He said next, then left")


# --- Caracteres invisibles --------------------------------------------------------------

async def test_format_characters_are_removed():
    dirty = BODY.replace("rain", "ra​in").replace("captain", "cap‍tain﻿")
    _, chapter = await parse(chapter_page(dirty))
    assert "The rain fell" in chapter.text
    assert "captain" in chapter.text
    assert not any(ch in chapter.text for ch in "​‍﻿")


# --- noscript ---------------------------------------------------------------------------

async def test_noscript_heading_is_not_the_title():
    html = chapter_page(
        BODY,
        extra="<noscript><h1>JavaScript Required</h1><p>Please enable JavaScript.</p></noscript>",
    )
    _, chapter = await parse(html)
    assert chapter.title != "JavaScript Required"
    assert "JavaScript" not in chapter.text


# --- Botones con la palabra repetida ----------------------------------------------------

@pytest.mark.parametrize("text", ["NextNext", "Next Next", "NextNextNext", "Siguiente Siguiente"])
def test_repeated_next_word_is_accepted(text):
    html = page(f'<a href="/novela/x/capitulo-6/">{text}</a>')
    assert find_next_candidates(html, PAGE_URL, PREFIX) == [f"{HOST}/novela/x/capitulo-6/"]


@pytest.mark.parametrize("text", ["PrevPrev", "Prev Prev", "Anterior Anterior"])
def test_repeated_prev_word_is_accepted(text):
    html = page(f'<a href="/novela/x/capitulo-4/">{text}</a>')
    assert find_prev_candidates(html, PAGE_URL, PREFIX) == [f"{HOST}/novela/x/capitulo-4/"]


@pytest.mark.parametrize(
    "text",
    ["Next novel", "Siguiente novela", "NextNextNextNext", "Next novel Next novel", "Nextext"],
)
def test_repeated_rule_still_requires_exact_words(text):
    html = page(f'<a href="/novela/x/capitulo-6/">{text}</a>')
    assert find_next_candidates(html, PAGE_URL, PREFIX) == []


# --- Título de la obra -------------------------------------------------------------------

@pytest.mark.parametrize(
    ("page_title", "expected"),
    [
        ("Chapter 1: Chapter 1 - The Artist Who Paints Dungeon | NovelDex", "The Artist Who Paints Dungeon"),
        ("Capítulo 5 - La novela de X", "La novela de X"),
        ("The Long Road – Chapter 12", "The Long Road"),
        ("Chapter 3 — Shadows: Book Two | Site", "Shadows"),
        ("Chapter 10", ""),
        ("", ""),
        ("Chapter of Fire - Story | Site", "Chapter of Fire"),
    ],
)
def test_work_title_from_page_title(page_title, expected):
    assert work_title_from_page_title(page_title) == expected


async def test_document_title_is_the_work_title():
    doc, chapter = await parse(
        chapter_page(BODY, title="Chapter 1: Chapter 1 - The Artist Who Paints Dungeon | NovelDex")
    )
    assert doc.title == "The Artist Who Paints Dungeon"


async def test_document_title_falls_back_to_the_chapter_title():
    doc, chapter = await parse(chapter_page(f"<h1>Chapter 7</h1>{BODY}", title="Chapter 7"))
    assert doc.title == chapter.title == "Chapter 7"


async def test_fixture_page_gets_work_title():
    doc, _ = await parse(read("text_next.html"))
    assert doc.title  # nunca vacío


# --- Configuración de trafilatura ------------------------------------------------------

async def test_broken_trafilatura_config_is_reloaded(monkeypatch, caplog):
    monkeypatch.setattr(generic_web, "_EXTRACT_CONFIG", configparser.ConfigParser())
    with caplog.at_level(logging.WARNING, logger="lector.content.generic_web"):
        _, chapter = await parse(chapter_page(BODY))
    assert len(chapter.paragraphs) == 3
    assert "min_extracted_size" in caplog.text
