import hashlib

import pymupdf
import pytest

from lector.content.pdf_source import PdfSource, file_doc_id
from lector.errors import DamagedDocument, ScannedPdf
from lector.models import SourceKind

BODY = 11


def prose(tag: str) -> str:
    return f"{tag} es una frase larga de ejemplo para que la página tenga texto suficiente."


async def test_extracts_text_with_pages(make_pdf):
    path = make_pdf(pages=[[(prose("Uno"), BODY)], [(prose("Dos"), BODY)], [(prose("Tres"), BODY)]])
    doc, chapter = await PdfSource().open(str(path))
    assert doc.kind is SourceKind.PDF
    assert doc.origin == str(path.resolve())
    assert [(p.text.split()[0], p.page) for p in chapter.paragraphs] == [
        ("Uno", 1), ("Dos", 2), ("Tres", 3),
    ]
    assert chapter.ref.locator == "pages:1-3"
    assert [s.page for s in chapter.sentences] == [1, 2, 3]


async def test_toc_chapters(make_pdf):
    path = make_pdf(
        pages=[[(prose("Uno"), BODY)], [(prose("Dos"), BODY)], [(prose("Tres"), BODY)]],
        toc=[[1, "Prólogo", 1], [2, "Sub", 2], [1, "Capítulo 1", 2]],
    )
    source = PdfSource()
    doc, first = await source.open(str(path))
    assert [c.title for c in doc.chapters] == ["Prólogo", "Capítulo 1"]
    assert [c.locator for c in doc.chapters] == ["pages:1-1", "pages:2-3"]
    assert [c.index for c in doc.chapters] == [0, 1]
    assert first.ref == doc.chapters[0]
    assert first.prev_ref is None and first.next_ref == doc.chapters[1]
    second = await source.load_chapter(doc.chapters[1])
    assert [p.page for p in second.paragraphs] == [2, 3]
    assert second.prev_ref == doc.chapters[0] and second.next_ref is None
    assert await source.list_chapters() == doc.chapters


async def test_heading_detection_without_toc(make_pdf):
    path = make_pdf(
        pages=[
            [("Capítulo 1", 20), (prose("Uno"), BODY)],
            [(prose("Dos"), BODY)],
            [("Epílogo", 20), (prose("Tres"), BODY)],
        ]
    )
    doc, _ = await PdfSource().open(str(path))
    assert [(c.title, c.locator) for c in doc.chapters] == [
        ("Capítulo 1", "pages:1-2"),
        ("Epílogo", "pages:3-3"),
    ]


async def test_small_font_heading_word_is_not_a_chapter(make_pdf):
    path = make_pdf(pages=[[("Capítulo 1 del libro, en letra normal.", BODY), (prose("Uno"), BODY)]])
    doc, _ = await PdfSource().open(str(path))
    assert [c.title for c in doc.chapters] == ["Documento completo"]
    assert doc.chapters[0].locator == "pages:1-1"


async def test_running_header_removed(make_pdf):
    pages = [[(prose(n), BODY)] for n in ("Uno", "Dos", "Tres", "Cuatro")]
    path = make_pdf(pages=pages, header="Mi Novela — Vol 1", numbers=True)
    _, chapter = await PdfSource().open(str(path))
    assert "Mi Novela" not in chapter.text
    assert [p.text.split()[0] for p in chapter.paragraphs] == ["Uno", "Dos", "Tres", "Cuatro"]


async def test_scanned_pdf_detected(tmp_path):
    doc = pymupdf.open()
    for _ in range(3):
        page = doc.new_page()
        page.draw_rect(pymupdf.Rect(50, 50, 500, 700), fill=(0.5, 0.5, 0.5))
    path = tmp_path / "scan.pdf"
    doc.save(path)
    doc.close()
    with pytest.raises(ScannedPdf):
        await PdfSource().open(str(path))


async def test_damaged_pdf(tmp_path):
    path = tmp_path / "roto.pdf"
    path.write_bytes(b"esto no es un pdf \x00\x01\x02" * 20)
    with pytest.raises(DamagedDocument):
        await PdfSource().open(str(path))


async def test_missing_file_is_damaged(tmp_path):
    with pytest.raises(DamagedDocument):
        await PdfSource().open(str(tmp_path / "no_existe.pdf"))


async def test_encrypted_pdf_is_damaged(tmp_path):
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "texto secreto " * 5)
    path = tmp_path / "cifrado.pdf"
    doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="clave", owner_pw="dueno")
    doc.close()
    with pytest.raises(DamagedDocument) as err:
        await PdfSource().open(str(path))
    assert "contraseña" in err.value.user_message


async def test_same_page_toc_entries_do_not_duplicate(make_pdf):
    path = make_pdf(
        pages=[[(prose(n), BODY)] for n in ("Uno", "Dos", "Tres")],
        toc=[[1, "A", 1], [1, "B", 2], [1, "C", 2], [1, "D", 3]],
    )
    source = PdfSource()
    doc, _ = await source.open(str(path))
    assert [(c.title, c.locator) for c in doc.chapters] == [
        ("A", "pages:1-1"), ("B", "pages:2-2"), ("D", "pages:3-3"),
    ]
    seen = []
    for ref in doc.chapters:
        chapter = await source.load_chapter(ref)
        assert (chapter.ref.index, chapter.title) == (ref.index, ref.title)
        seen += [p.text for p in chapter.paragraphs]
    assert len(seen) == len(set(seen)) == 3


async def test_load_chapter_unknown_ref(make_pdf):
    from lector.models import ChapterRef

    path = make_pdf(pages=[[(prose("Uno"), BODY)]])
    source = PdfSource()
    await source.open(str(path))
    with pytest.raises(DamagedDocument):
        await source.load_chapter(ChapterRef(9, "x", "pages:5-6"))


async def test_hyphen_rejoin(make_pdf):
    text = "Ella caminaba por la ca-\nlle con una tran-\nquilidad absoluta y un gesto anti-\nGuerra."
    path = make_pdf(pages=[[(text, BODY)]])
    _, chapter = await PdfSource().open(str(path))
    assert "calle" in chapter.text and "tranquilidad" in chapter.text
    assert "ca-" not in chapter.text
    assert "anti- Guerra" in chapter.text  # mayúscula siguiente: no es corte de palabra


async def test_doc_id_and_hash(make_pdf):
    path = make_pdf(pages=[[(prose("Uno"), BODY)]])
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert file_doc_id(path) == (digest[:16], digest)
    doc, _ = await PdfSource().open(str(path))
    assert (doc.doc_id, doc.file_hash) == (digest[:16], digest)


async def test_open_reports_pdf_adapter(make_pdf):
    path = make_pdf(pages=[[(prose("Uno"), BODY)]])
    doc, _ = await PdfSource().open(str(path))
    assert doc.adapter == "pdf" and doc.index_page is False


# --- Límites de tamaño y de páginas (revisión final, menor 1) ---


async def test_file_size_cap(make_pdf, monkeypatch):
    import lector.content.pdf_source as mod
    from lector.errors import DocumentTooLarge

    path = make_pdf(pages=[[(prose("Uno"), BODY)]])
    monkeypatch.setattr(mod, "_MAX_FILE_BYTES", path.stat().st_size - 1)
    monkeypatch.setattr(mod, "file_doc_id", lambda p: pytest.fail("no debe leer el archivo"))
    with pytest.raises(DocumentTooLarge) as exc:
        await PdfSource().open(str(path))
    assert "demasiado grande" in exc.value.user_message
    assert exc.value.recoverable is False


async def test_page_count_cap(make_pdf, monkeypatch):
    import lector.content.pdf_source as mod
    from lector.errors import DocumentTooLarge

    path = make_pdf(pages=[[(prose("Uno"), BODY)], [(prose("Dos"), BODY)], [(prose("Tres"), BODY)]])
    monkeypatch.setattr(mod, "_MAX_PAGES", 2)
    with pytest.raises(DocumentTooLarge) as exc:
        await PdfSource().open(str(path))
    assert "páginas" in exc.value.user_message


async def test_at_the_caps_still_opens(make_pdf, monkeypatch):
    import lector.content.pdf_source as mod

    path = make_pdf(pages=[[(prose("Uno"), BODY)], [(prose("Dos"), BODY)]])
    monkeypatch.setattr(mod, "_MAX_FILE_BYTES", path.stat().st_size)
    monkeypatch.setattr(mod, "_MAX_PAGES", 2)
    doc, _ = await PdfSource().open(str(path))
    assert doc.chapters


def test_default_caps():
    import lector.content.pdf_source as mod

    assert mod._MAX_FILE_BYTES == 500 * 1024 * 1024
    assert mod._MAX_PAGES == 5000


# --- PDF reales de novelas ligeras (traducciones hechas con Word) ---


def _novel_pdf(path, pages, *, header=None, header_y=66.0, footer=None, landscape=()):
    """PDF a mano: cada página es una lista de (texto, tamaño) en bloques separados.

    El encabezado va con insert_text en la línea base `header_y`: el rabo de las letras
    puede asomar fuera del margen aunque la línea esté en él. Las páginas de
    `landscape` (desde 1) son apaisadas, como una ilustración a doble página.
    """
    doc = pymupdf.open()
    for number, items in enumerate(pages, start=1):
        w, h = (842, 595) if number in landscape else (595, 842)
        page = doc.new_page(width=w, height=h)
        if header:
            page.insert_text((50, header_y), header, fontsize=11)
        if footer:
            page.insert_text((50, h - 30), footer, fontsize=11)
        y = 100.0
        for text, size in items:
            rows = sum(1 + len(part) // 60 for part in text.split("\n"))
            height = 20 + size * 1.4 * rows
            page.insert_textbox(pymupdf.Rect(50, y, w - 50, y + height), text, fontsize=size)
            y += height + 8
    doc.save(path)
    doc.close()
    return path


async def test_running_header_whose_descenders_leave_the_margin(tmp_path):
    pages = [[(prose(n), BODY)] for n in ("Uno", "Dos", "Tres", "Cuatro")]
    path = _novel_pdf(tmp_path / "n.pdf", pages, header="Mi Novela – Volumen 4", footer="Traducciones")
    _, chapter = await PdfSource().open(str(path))
    assert "Mi Novela" not in chapter.text and "Traducciones" not in chapter.text
    assert [p.text.split()[0] for p in chapter.paragraphs] == ["Uno", "Dos", "Tres", "Cuatro"]


async def test_running_header_on_a_landscape_page(tmp_path):
    pages = [[(prose(n), BODY)] for n in ("Uno", "Dos", "Tres", "Cuatro")]
    path = _novel_pdf(tmp_path / "n.pdf", pages, header="Mi Novela – Volumen 4", landscape=(3,))
    _, chapter = await PdfSource().open(str(path))
    assert "Mi Novela" not in chapter.text
    assert [p.text.split()[0] for p in chapter.paragraphs] == ["Uno", "Dos", "Tres", "Cuatro"]


async def test_repeated_line_inside_the_body_is_kept(tmp_path):
    """Una frase que se repite en muchas páginas pero no está arriba ni abajo se lee."""
    pages = [[(prose(n), BODY), ("Eh, vaya.", BODY), (prose("Fin"), BODY)] for n in ("Uno", "Dos", "Tres")]
    path = _novel_pdf(tmp_path / "n.pdf", pages, header="Mi Novela")
    _, chapter = await PdfSource().open(str(path))
    assert [p.text for p in chapter.paragraphs].count("Eh, vaya.") == 3


async def test_contents_page_is_not_a_chapter_nor_read(tmp_path):
    entries = [("Contenido", 22), ("Prólogo: El Comienzo", 16), ("Capítulo Uno: El Viaje", 16),
               ("Epílogo: La Vuelta", 16)]
    pages = [
        entries,
        [("Prólogo: El Comienzo", 18), (prose("Uno"), BODY)],
        [("Capítulo Uno: El Viaje", 18), (prose("Dos"), BODY)],
        [("Epílogo: La Vuelta", 18), (prose("Tres"), BODY)],
    ]
    source = PdfSource()
    doc, first = await source.open(str(_novel_pdf(tmp_path / "n.pdf", pages)))
    assert [(c.title, c.locator) for c in doc.chapters] == [
        ("Prólogo: El Comienzo", "pages:1-2"),
        ("Capítulo Uno: El Viaje", "pages:3-3"),
        ("Epílogo: La Vuelta", "pages:4-4"),
    ]
    assert [p.text.split()[0] for p in first.paragraphs] == ["Prólogo:", "Uno"]


async def test_contents_page_in_body_size_is_not_read(tmp_path):
    entries = [("Índice", BODY), ("Capítulo 1 .... 2", BODY), ("Capítulo 2 .... 3", BODY),
               ("Capítulo 3 .... 4", BODY)]
    pages = [entries] + [[(f"Capítulo {n}", 20), (prose(w), BODY)] for n, w in ((1, "Uno"), (2, "Dos"), (3, "Tres"))]
    doc, first = await PdfSource().open(str(_novel_pdf(tmp_path / "n.pdf", pages)))
    assert [c.title for c in doc.chapters] == ["Capítulo 1", "Capítulo 2", "Capítulo 3"]
    assert "...." not in first.text


async def test_heading_over_two_lines_keeps_the_whole_title(tmp_path):
    pages = [
        [("Capítulo Uno: Las Responsabilidades\nde un Nivel Ocho", 18), (prose("Uno"), BODY)],
        [("Capítulo Dos: Corto", 18), (prose("Dos"), BODY)],
    ]
    doc, _ = await PdfSource().open(str(_novel_pdf(tmp_path / "n.pdf", pages)))
    assert [c.title for c in doc.chapters] == [
        "Capítulo Uno: Las Responsabilidades de un Nivel Ocho", "Capítulo Dos: Corto",
    ]


async def test_light_novel_extra_sections_are_chapters(tmp_path):
    titles = ["Epílogo: Fin", "Interludio: Pausa", "Historia Paralela: Los Primeros Pasos",
              "Short Story: Ánimo", "Side Story: Otra", "Bonus Story:\nLa Colección",
              "Palabras del autor", "Afterword"]
    pages = [[(t, 18), (prose(f"Texto{i}"), BODY)] for i, t in enumerate(titles)]
    doc, _ = await PdfSource().open(str(_novel_pdf(tmp_path / "n.pdf", pages)))
    assert [c.title for c in doc.chapters] == [t.replace("\n", " ") for t in titles]




async def test_paragraph_cut_by_a_page_break_is_joined(tmp_path):
    pages = [
        [(prose("Uno"), BODY), ("Ella abrió la puerta y, sin mirar atrás, pre-", BODY)],
        [("guntó si había alguien en casa.", BODY), ("Esperó un momento y", BODY)],
        [],  # ilustración a página completa en medio de la frase
        [("luego se fue.", BODY), ("Fin del día.", BODY)],
        [("no era el fin.", BODY), ("Al final se lo dijo a", BODY)],
        [("Tino en voz baja.", BODY), ("Cansado, hice lo de siempre", BODY), ("rendirme.", BODY)],
    ]
    _, chapter = await PdfSource().open(str(_novel_pdf(tmp_path / "n.pdf", pages)))
    assert [(p.text, p.page) for p in chapter.paragraphs] == [
        (prose("Uno"), 1),
        ("Ella abrió la puerta y, sin mirar atrás, preguntó si había alguien en casa.", 1),
        ("Esperó un momento y luego se fue.", 2),
        ("Fin del día.", 4),
        ("no era el fin.", 5),  # la página anterior acababa la frase
        ("Al final se lo dijo a Tino en voz baja.", 5),
        ("Cansado, hice lo de siempre rendirme.", 6),
    ]
    assert [s.text for s in chapter.sentences][1:3] == [
        "Ella abrió la puerta y, sin mirar atrás, preguntó si había alguien en casa.",
        "Esperó un momento y luego se fue.",
    ]


async def test_heading_at_the_bottom_of_a_page_is_not_joined(tmp_path):
    pages = [
        [(prose("Uno"), BODY), ("Capítulo Dos: El viaje", 18)],
        [("Tino salió de casa temprano.", BODY)],
    ]
    _, chapter = await PdfSource().open(str(_novel_pdf(tmp_path / "n.pdf", pages)))
    assert [p.text for p in chapter.paragraphs][1:] == [
        "Capítulo Dos: El viaje", "Tino salió de casa temprano.",
    ]
