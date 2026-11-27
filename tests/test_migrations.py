from __future__ import annotations

import sqlite3

from lector.content.segmenter import build_chapter_text
from lector.models import Chapter, ChapterRef, Document, Position, SourceKind
from lector.persistence import database
from lector.persistence.database import SCHEMA_VERSION, open_database
from lector.persistence.repositories import (
    ChapterRepo, DocumentRepo, ProgressRecord, ProgressRepo,
)


def make_chapter() -> Chapter:
    ref = ChapterRef(0, "Uno", "c1")
    text, paras, sents = build_chapter_text([("Hola mundo. Segunda frase.", None)])
    return Chapter(ref, "Uno", text, paras, sents, None, None)


def _version(conn) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _columns(conn, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _v0_database(path) -> None:
    raw = sqlite3.connect(str(path))
    raw.executescript(database.SCHEMA)
    raw.execute(
        "INSERT INTO documents(doc_id, kind, origin, title, chapters_json, created_at) "
        "VALUES('d1','url','https://x/1','Novela','[]',1.0)")
    raw.execute(
        "INSERT INTO progress(doc_id, kind, origin, title, last_read_at, chapter_index, "
        "chapter_locator, chapter_url, page, paragraph_index, sentence_index, char_offset, "
        "last_chunk_id, edge_voice, piper_voice, speed, session_state) "
        "VALUES('d1','url','https://x/1','Novela',5.0,0,'https://x/1','https://x/1',NULL,"
        "1,7,0,NULL,'e','p',1.0,'PAUSED')")
    raw.commit()
    assert raw.execute("PRAGMA user_version").fetchone()[0] == 0
    raw.close()


def test_migrates_v0_database_keeping_progress(tmp_path):
    path = tmp_path / "lector.db"
    _v0_database(path)
    conn = open_database(path)
    try:
        assert SCHEMA_VERSION == 1
        assert _version(conn) == SCHEMA_VERSION
        rec = ProgressRepo(conn).get("d1")
        assert rec is not None
        assert rec.position.sentence_index == 7
        assert rec.translated is False
        assert DocumentRepo(conn).get_translate("d1") is None
    finally:
        conn.close()


def test_migration_is_idempotent(tmp_path):
    path = tmp_path / "lector.db"
    _v0_database(path)
    open_database(path).close()
    conn = open_database(path)
    try:
        assert _version(conn) == 1
        assert ProgressRepo(conn).get("d1").position.sentence_index == 7
    finally:
        conn.close()


def test_fresh_database_has_new_columns(tmp_path):
    conn = open_database(tmp_path / "lector.db")
    try:
        assert _version(conn) == SCHEMA_VERSION
        assert "translate" in _columns(conn, "documents")
        assert "translated" in _columns(conn, "progress")
    finally:
        conn.close()


def test_newer_database_untouched(tmp_path):
    path = tmp_path / "lector.db"
    raw = sqlite3.connect(str(path))
    raw.executescript(database.SCHEMA)
    raw.execute("PRAGMA user_version = 99")
    raw.commit()
    raw.close()
    conn = open_database(path)
    try:
        assert _version(conn) == 99
        assert "translate" not in _columns(conn, "documents")
    finally:
        conn.close()


def test_failed_step_rolls_back_with_version(tmp_path, monkeypatch):
    path = tmp_path / "lector.db"
    _v0_database(path)
    monkeypatch.setattr(database, "MIGRATIONS", [
        "ALTER TABLE documents ADD COLUMN translate INTEGER NULL; "
        "ALTER TABLE no_such_table ADD COLUMN x INTEGER"])
    raw = sqlite3.connect(str(path), isolation_level=None)
    try:
        try:
            database.migrate(raw)
        except sqlite3.Error:
            pass
        else:
            raise AssertionError("debía fallar")
        assert raw.execute("PRAGMA user_version").fetchone()[0] == 0
        assert "translate" not in _columns(raw, "documents")
    finally:
        raw.close()


def test_translate_flag_roundtrip(tmp_path):
    conn = open_database(tmp_path / "lector.db")
    try:
        repo = DocumentRepo(conn)
        doc = Document("d1", SourceKind.URL, "https://x/1", "N", None, None, None,
                       [ChapterRef(0, "Uno", "https://x/1")])
        repo.upsert(doc, None, None, None)
        assert repo.get_translate("d1") is None
        repo.set_translate("d1", True)
        assert repo.get_translate("d1") is True
        repo.set_translate("d1", False)
        assert repo.get_translate("d1") is False
        repo.set_translate("d1", None)
        assert repo.get_translate("d1") is None
        repo.set_translate("d1", True)
        repo.upsert(doc, None, None, None)
        assert repo.get_translate("d1") is True
        assert repo.get_translate("nope") is None
    finally:
        conn.close()


def test_purge_keeps_pasted_text(tmp_path):
    conn = open_database(tmp_path / "lector.db")
    try:
        docs, chapters = DocumentRepo(conn), ChapterRepo(conn)
        for doc_id, kind in (("t", SourceKind.TEXT), ("u", SourceKind.URL)):
            docs.upsert(Document(doc_id, kind, "o", "T", None, None, None, []), None, None, None)
            chapters.save(doc_id, make_chapter(), True)
        loc = make_chapter().ref.locator
        chapters.purge_all_text()
        assert chapters.get_text("t", loc) is not None
        assert chapters.get_text("u", loc) is None
    finally:
        conn.close()
