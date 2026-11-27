from __future__ import annotations

import sqlite3
import time

import pytest

from lector.content.segmenter import build_chapter_text
from lector.errors import DatabaseLocked, ResourceExhausted
from lector.models import Chapter, ChapterRef, Document, Position, SourceKind
from lector.persistence import repositories
from lector.persistence.database import open_database
from lector.persistence.repositories import (
    ChapterRepo, ChunkLogRepo, DocumentRepo, ProgressRecord, ProgressRepo,
    SettingsRepo, VoicesCacheRepo,
)

REFS = [ChapterRef(0, "Uno", "https://x/1"), ChapterRef(1, "Dos", "https://x/2")]


def make_doc() -> Document:
    return Document("doc1", SourceKind.URL, "https://x/1", "Novela", "https://x/1",
                    "https://x/", None, list(REFS))


def make_chapter() -> Chapter:
    text, paras, sents = build_chapter_text(
        [("Hola mundo. Segunda frase.", None), ("Otro párrafo aquí.", 3)])
    return Chapter(REFS[0], "Uno", text, paras, sents, REFS[1], None)


def make_record(**kw) -> ProgressRecord:
    base = dict(
        doc_id="doc1", kind=SourceKind.URL, origin="https://x/1", title="Novela",
        last_read_at=1000.5, position=Position(1, "https://x/2", 2, 5, 17, 3),
        chapter_url="https://x/2", last_chunk_id="doc1:1:2:5-5", edge_voice="es-MX-DaliaNeural",
        piper_voice="p", speed=1.25, session_state="PAUSED")
    base.update(kw)
    return ProgressRecord(**base)


@pytest.fixture
def conn(tmp_path):
    c = open_database(tmp_path / "lector.db")
    yield c
    c.close()


def test_progress_roundtrip(conn):
    DocumentRepo(conn).upsert(make_doc(), None, 10, 1.0)
    repo = ProgressRepo(conn)
    rec = make_record()
    repo.save(rec)
    assert repo.get("doc1") == rec
    assert repo.get("nope") is None
    listed = DocumentRepo(conn).list_recent()
    assert listed[0][0] == make_doc() and listed[0][1] == rec


def test_progress_survives_reopen(tmp_path):
    path = tmp_path / "lector.db"
    c = open_database(path)
    DocumentRepo(c).upsert(make_doc(), None, None, None)
    rec = make_record()
    ProgressRepo(c).save(rec)
    c.close()
    c2 = open_database(path)
    try:
        assert not c2.recovered_from_corruption
        assert ProgressRepo(c2).get("doc1") == rec
    finally:
        c2.close()


def test_chapter_text_rebuilds_identically(conn):
    DocumentRepo(conn).upsert(make_doc(), None, None, None)
    ch = make_chapter()
    repo = ChapterRepo(conn)
    repo.save("doc1", ch, True)
    got = repo.get_text("doc1", ch.ref.locator)
    assert got.text == ch.text and got.sentences == ch.sentences
    assert got.paragraphs == ch.paragraphs and got.next_ref == REFS[1]
    repo.purge_text("doc1")
    assert repo.get_text("doc1", ch.ref.locator) is None


def test_purge_all_text_clears_every_document(conn):
    repo, ch = ChapterRepo(conn), make_chapter()
    for doc_id in ("doc1", "doc2"):
        repo.save(doc_id, ch, True)
    repo.purge_all_text()
    for doc_id in ("doc1", "doc2"):
        assert repo.get_text(doc_id, ch.ref.locator) is None
        assert repo.title(doc_id, ch.ref.locator) == "Uno"  # el título se conserva
    row = conn.execute(
        "SELECT COUNT(*) FROM chapters WHERE text IS NOT NULL OR paragraphs_json IS NOT NULL"
    ).fetchone()
    assert row[0] == 0


def test_store_text_false_keeps_no_text(conn):
    ch = make_chapter()
    repo = ChapterRepo(conn)
    repo.save("doc1", ch, False)
    row = conn.execute("SELECT text, paragraphs_json, title FROM chapters WHERE doc_id='doc1'").fetchone()
    assert row[0] is None and row[1] is None and row[2] == "Uno"
    assert repo.get_text("doc1", ch.ref.locator) is None


def test_corrupt_db_is_quarantined(tmp_path):
    path = tmp_path / "lector.db"
    path.write_bytes(b"\x00garbage not sqlite" * 200)
    c = open_database(path)
    try:
        assert c.recovered_from_corruption is True
        assert list(tmp_path.glob("lector.db.corrupt-*"))
        assert c.execute("SELECT count(*) FROM documents").fetchone()[0] == 0
    finally:
        c.close()


def test_settings_defaults(conn):
    s = SettingsRepo(conn)
    assert s.get("edge_voice") == "es-MX-DaliaNeural"
    assert s.get("speed") == 1.0
    assert s.get("edge_retries") == 3
    assert s.get("preferred_engine") == "edge" and s.get("first_run_done") is False
    assert s.get("work_prefix_overrides") == {}
    assert s.get("piper_voice") == "es_ES-sharvard-medium" and s.get("piper_speaker") == "F"
    assert s.get("language") == "es-MX"
    s.set("speed", 1.5)
    s.set("work_prefix_overrides", {"a": "b"})
    assert s.get("speed") == 1.5 and s.get("work_prefix_overrides") == {"a": "b"}


def test_chunk_log_prune(conn):
    log = ChunkLogRepo(conn)
    log.record("old", "edge", "ok")
    log.record("new", "piper", "fail")
    conn.execute("UPDATE chunk_log SET at=? WHERE chunk_id='old'", (time.time() - 40 * 86400,))
    log.prune(30)
    ids = [r[0] for r in conn.execute("SELECT chunk_id FROM chunk_log")]
    assert ids == ["new"]


def test_voices_cache(conn):
    v = VoicesCacheRepo(conn)
    assert v.load() == []
    v.save([{"name": "a"}])
    v.save([{"name": "b"}])
    assert v.load() == [{"name": "b"}]


class _FailingConn:
    def __init__(self, exc):
        self.exc = exc
        self.calls = 0

    def execute(self, *a, **k):
        self.calls += 1
        raise self.exc

    def commit(self): pass
    def rollback(self): pass


def test_disk_full_maps_to_resource_exhausted():
    repo = SettingsRepo(_FailingConn(sqlite3.OperationalError("database or disk is full")))
    with pytest.raises(ResourceExhausted):
        repo.set("speed", 2.0)


def test_enospc_maps_to_resource_exhausted():
    import errno
    repo = SettingsRepo(_FailingConn(OSError(errno.ENOSPC, "no space")))
    with pytest.raises(ResourceExhausted):
        repo.set("speed", 2.0)


def test_locked_retries_then_raises(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(repositories.time, "sleep", sleeps.append)
    fake = _FailingConn(sqlite3.OperationalError("database is locked"))
    with pytest.raises(DatabaseLocked):
        SettingsRepo(fake).set("speed", 2.0)
    assert sleeps == [0.2, 0.4, 0.8] and fake.calls == 4


def test_progress_roundtrip_page_none(conn):
    DocumentRepo(conn).upsert(make_doc(), None, None, None)
    rec = make_record(position=Position(0, "https://x/1", 0, 0, 0, None))
    ProgressRepo(conn).save(rec)
    assert ProgressRepo(conn).get("doc1") == rec


def test_unopenable_db_is_not_quarantined(tmp_path):
    from lector.errors import DatabaseCorrupt
    path = tmp_path / "missing_dir" / "lector.db"
    with pytest.raises(DatabaseCorrupt) as ei:
        open_database(path)
    assert ei.value.recoverable is False
    assert not list(tmp_path.rglob("*corrupt*"))


def test_readonly_db_is_not_quarantined(tmp_path):
    import os
    path = tmp_path / "lector.db"
    c = open_database(path)
    DocumentRepo(c).upsert(make_doc(), None, None, None)
    c.close()
    for f in tmp_path.iterdir():
        os.chmod(f, 0o444)
    os.chmod(tmp_path, 0o555)
    try:
        try:
            c2 = open_database(path)
            c2.close()
        except Exception:
            pass
        assert not list(tmp_path.glob("*corrupt*"))
        assert path.exists()
    finally:
        os.chmod(tmp_path, 0o755)


def test_malformed_db_with_valid_header_is_quarantined(tmp_path):
    path = tmp_path / "lector.db"
    c = open_database(path)
    for i in range(300):
        DocumentRepo(c).upsert(
            Document(f"d{i}", SourceKind.URL, "o" * 200, "t" * 200, None, None, None, []),
            None, None, None)
    c.close()
    data = bytearray(path.read_bytes())
    assert len(data) > 8192
    data[4096:] = b"\xff" * (len(data) - 4096)
    path.write_bytes(bytes(data))
    (tmp_path / "lector.db-wal").write_bytes(b"")
    (tmp_path / "lector.db-shm").write_bytes(b"")
    c2 = open_database(path)
    try:
        assert c2.recovered_from_corruption is True
        assert list(tmp_path.glob("lector.db.corrupt-*"))
        assert c2.execute("SELECT count(*) FROM documents").fetchone()[0] == 0
    finally:
        c2.close()


def test_quarantine_moves_wal_and_shm(tmp_path):
    from lector.persistence.database import _quarantine
    path = tmp_path / "lector.db"
    for suffix in ("", "-wal", "-shm"):
        (tmp_path / f"lector.db{suffix}").write_bytes(b"x")
    _quarantine(path)
    assert not path.exists()
    assert len(list(tmp_path.glob("lector.db.corrupt-*-wal"))) == 1
    assert len(list(tmp_path.glob("lector.db.corrupt-*-shm"))) == 1


def test_chapter_title_lookup(conn):
    ch = make_chapter()
    repo = ChapterRepo(conn)
    repo.save("doc1", ch, False)  # el título se guarda aunque no se guarde el texto
    assert repo.title("doc1", ch.ref.locator) == "Uno"
    assert repo.title("doc1", "otro") is None


def test_delete_if_unread_removes_document_and_chapters(conn):
    docs, chapters, progress = DocumentRepo(conn), ChapterRepo(conn), ProgressRepo(conn)
    doc = make_doc()
    docs.upsert(doc, None, None, None)
    chapters.save(doc.doc_id, make_chapter(), True)

    assert docs.delete_if_unread(doc.doc_id) is True

    assert docs.get(doc.doc_id) is None
    assert chapters.title(doc.doc_id, make_chapter().ref.locator) is None


def test_delete_if_unread_keeps_documents_with_progress(conn):
    docs, progress = DocumentRepo(conn), ProgressRepo(conn)
    doc = make_doc()
    docs.upsert(doc, None, None, None)
    progress.save(make_record(doc_id=doc.doc_id))

    assert docs.delete_if_unread(doc.doc_id) is False
    assert docs.get(doc.doc_id) is not None


def test_progress_translated_roundtrip(conn):
    DocumentRepo(conn).upsert(make_doc(), None, 10, 1.0)
    repo = ProgressRepo(conn)
    assert make_record().translated is False
    rec = make_record(translated=True)
    repo.save(rec)
    assert repo.get("doc1").translated is True
    assert repo.latest().translated is True
    assert DocumentRepo(conn).list_recent()[0][1].translated is True
    repo.save(make_record(translated=False))
    assert repo.get("doc1").translated is False


def test_chapter_save_refuses_translated(conn):
    import dataclasses
    DocumentRepo(conn).upsert(make_doc(), None, 10, 1.0)
    chapter = dataclasses.replace(make_chapter(), translated=True)
    with pytest.raises(ValueError):
        ChapterRepo(conn).save("doc1", chapter, True)
    assert ChapterRepo(conn).get_text("doc1", REFS[0].locator) is None


def test_chapter_set_next_keeps_text(conn):
    DocumentRepo(conn).upsert(make_doc(), None, 10, 1.0)
    repo = ChapterRepo(conn)
    original = make_chapter()
    repo.save("doc1", original, True)

    repo.set_next("doc1", REFS[0].locator, "https://x/otro")

    stored = repo.get_text("doc1", REFS[0].locator)
    assert stored.text == original.text
    assert stored.next_ref.locator == "https://x/otro"
