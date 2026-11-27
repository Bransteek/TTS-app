"""Ventana: insignia «Traducido», interruptor, actividad y «Pegar texto…»."""
from __future__ import annotations

import asyncio

from PySide6.QtWidgets import QDialog

from lector.models import SourceKind
from lector.ui.paste_dialog import PasteTextDialog
from tests.test_ui import (
    WAIT_MS,
    ctl,  # noqa: F401
    conn,  # noqa: F401
    make_chapter,
    make_doc,
    make_progress,
    make_window,  # noqa: F401
    wait_call,
    worker,  # noqa: F401
)

TOOLS = object()  # basta con que no sea None


def _chapter(translated: bool):
    chapter = make_chapter()
    chapter.translated = translated
    return chapter


def test_badge_and_toggle_follow_chapter(qtbot, make_window, ctl):
    window = make_window(show=True, translation=TOOLS)
    assert window.translated_label.text() == "Traducido del inglés"
    assert window.translate_check.text() == "Leer traducido al español"
    window.test_bridge.document_sig.emit(make_doc(), _chapter(True))
    assert window.translated_label.isVisible()
    assert window.translate_check.isVisible()
    assert window.translate_check.isChecked()
    window.test_bridge.document_sig.emit(make_doc(), _chapter(False))
    assert not window.translated_label.isVisible()
    assert window.translate_check.isVisible()
    assert not window.translate_check.isChecked()
    assert not [c for c in ctl.calls if c[0] == "set_translate"]


def test_toggle_calls_set_translate(qtbot, make_window, ctl):
    window = make_window(show=True, translation=TOOLS)
    window.test_bridge.document_sig.emit(make_doc(), _chapter(True))
    window.translate_check.click()
    assert wait_call(qtbot, ctl, "set_translate") == ("set_translate", "doc-1", False)


def test_toggle_hidden_without_translation(qtbot, make_window):
    window = make_window(show=True)
    assert not window.translate_check.isVisible()
    window.test_bridge.document_sig.emit(make_doc(), _chapter(True))
    assert not window.translate_check.isVisible()


def test_activity_shown_in_status_bar(qtbot, make_window):
    window = make_window(show=True)
    window.test_bridge.activity_sig.emit("Descargando el traductor… 42 %")
    assert window.activity_label.text() == "Descargando el traductor… 42 %"
    assert window.activity_label.isVisible()
    window.test_bridge.activity_sig.emit("")
    assert not window.activity_label.isVisible()


def _accept_with(monkeypatch, text):
    monkeypatch.setattr(PasteTextDialog, "exec", lambda self: (
        self.text_edit.setPlainText(text), QDialog.DialogCode.Accepted)[1])


def test_paste_reads_text(qtbot, make_window, ctl, monkeypatch):
    ctl.open_result = (make_doc(kind=SourceKind.TEXT, adapter="text"), make_chapter(), None)
    window = make_window(show=True)
    _accept_with(monkeypatch, "Hello there.")
    window.url_edit.setText("https://example.com/previo")
    window.paste_button.click()
    wait_call(qtbot, ctl, "play", "doc-1", None)
    assert window.url_edit.text() == "https://example.com/previo"
    assert [c[0] for c in ctl.calls] == ["open_text", "play"]
    assert ctl.calls[0] == ("open_text", "Hello there.")


def test_paste_cancel_does_nothing(qtbot, make_window, ctl, monkeypatch):
    window = make_window(show=True)
    monkeypatch.setattr(PasteTextDialog, "exec", lambda self: QDialog.DialogCode.Rejected)
    window.paste_button.click()
    qtbot.wait(100)
    assert ctl.calls == []


def test_paste_button_disabled_while_opening(qtbot, make_window):
    window = make_window(show=True)
    window._set_opening(True)
    assert not window.paste_button.isEnabled()
    window._set_opening(False)
    assert window.paste_button.isEnabled()


def test_paste_dialog_read_needs_text(qtbot):
    dialog = PasteTextDialog()
    qtbot.addWidget(dialog)
    assert dialog.windowTitle() == "Pegar texto"
    assert not dialog.read_button.isEnabled()
    dialog.text_edit.setPlainText("Hola")
    assert dialog.read_button.isEnabled()
    assert dialog.text() == "Hola"


def test_history_text_document_leaves_url_box(qtbot, make_window, ctl):
    window = make_window(show=True)
    window.url_edit.setText("https://example.com/previo")
    doc = make_doc(kind=SourceKind.TEXT, adapter="text")
    doc.origin = "text:abc123"
    window._open_from_history(doc, make_progress(doc), None)
    assert window.url_edit.text() == "https://example.com/previo"


def test_toggle_hidden_while_other_document_loads(qtbot, make_window, ctl):
    window = make_window(show=True, translation=TOOLS)
    window.test_bridge.document_sig.emit(make_doc(), _chapter(True))
    assert window.translate_check.isVisible() and window.translated_label.isVisible()
    window._play("doc-2", None)
    wait_call(qtbot, ctl, "play", "doc-2", None)
    assert not window.translate_check.isVisible()
    assert not window.translated_label.isVisible()
    assert not window.translate_check.isChecked()
    window.test_bridge.document_sig.emit(make_doc(doc_id="doc-2"), _chapter(False))
    assert window.translate_check.isVisible() and not window.translate_check.isChecked()
    window.translate_check.click()
    assert wait_call(qtbot, ctl, "set_translate") == ("set_translate", "doc-2", True)


# --- pestaña «Traducción» de la configuración ------------------------------------------------

import httpx  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtWidgets import QMessageBox  # noqa: E402

from lector.translate import TranslationTools  # noqa: E402
from lector.translate.engine import LocalTranslator  # noqa: E402
from lector.translate.model_manager import TranslationModelManager  # noqa: E402
from lector.ui.translation_setup import TranslationPanel, TranslatorDownloads  # noqa: E402
from tests.test_translation_models import FILES, make_zip  # noqa: E402


def _tools(tmp_path, handler=None):
    package = make_zip(FILES)
    handler = handler or (lambda request: httpx.Response(200, content=package))
    manager = TranslationModelManager(
        tmp_path / "translate-models", transport=httpx.MockTransport(handler))
    translator = LocalTranslator(manager.model_dir, loader=lambda _d: None)
    return TranslationTools(manager, translator)


def _panel(qtbot, worker, tools):
    downloads = TranslatorDownloads(worker, tools)
    panel = TranslationPanel(worker, tools, downloads)
    qtbot.addWidget(panel)
    qtbot.waitUntil(lambda: panel.loaded, timeout=WAIT_MS)
    return panel


def test_translation_tab_present_only_with_tools(qtbot, tmp_path, worker, conn, ctl):
    from lector.persistence.repositories import (
        ChapterRepo, SettingsRepo, VoicesCacheRepo,
    )
    from lector.tts.piper_engine import PiperModelManager
    from lector.ui.piper_setup import PiperDownloads
    from lector.ui.settings_dialog import SettingsDialog, SettingsServices

    models = PiperModelManager(tmp_path / "voces")

    def build(tools):
        services = SettingsServices(
            worker, ctl, SettingsRepo(conn), models, VoicesCacheRepo(conn),
            ChapterRepo(conn), PiperDownloads(worker, models), translation=tools,
        )
        dialog = SettingsDialog(services)
        qtbot.addWidget(dialog)
        return dialog

    titles = lambda d: [d.tabs.tabText(i) for i in range(d.tabs.count())]  # noqa: E731
    assert "Traducción" not in titles(build(None))
    with_tools = titles(build(_tools(tmp_path)))
    assert with_tools[with_tools.index("Lectura") + 1] == "Traducción"


def test_status_not_installed_then_download(qtbot, tmp_path, worker):
    import threading

    seen_threads: list[int] = []

    def handler(request):
        seen_threads.append(threading.get_ident())
        return httpx.Response(200, content=make_zip(FILES))

    tools = _tools(tmp_path, handler)
    panel = _panel(qtbot, worker, tools)
    assert panel.status_label.text() == (
        "No instalado. Se descargará solo (88 MB) cuando una obra en inglés lo necesite.")
    assert panel.download_button.isHidden() is False
    assert panel.delete_button.isHidden()
    texts: list[str] = []
    panel._downloads.progress.connect(lambda _f: texts.append(panel.status_label.text()))
    panel.download_button.click()
    assert panel.status_label.text() == "Descargando… 0 %"
    qtbot.waitUntil(lambda: tools.manager.is_installed()
                    and panel.status_label.text().startswith("Instalado ("), timeout=WAIT_MS)
    assert panel.status_label.text().endswith(" MB en disco).")
    assert any(t.startswith("Descargando…") for t in texts)
    assert seen_threads and threading.get_ident() not in seen_threads
    assert panel.download_button.isHidden() and not panel.delete_button.isHidden()


def _preinstall(tools):
    import asyncio
    asyncio.run(tools.manager.download())


def test_delete_unloads_then_deletes(qtbot, tmp_path, worker, monkeypatch):
    tools = _tools(tmp_path)
    _preinstall(tools)
    order: list[str] = []
    real_unload, real_delete = tools.translator.unload, tools.manager.delete
    monkeypatch.setattr(tools.translator, "unload", lambda: (order.append("unload"), real_unload()))
    monkeypatch.setattr(tools.manager, "delete", lambda: (order.append("delete"), real_delete()))
    panel = _panel(qtbot, worker, tools)
    assert panel.status_label.text().startswith("Instalado (")
    assert not panel.delete_button.isHidden()

    asked: list[str] = []

    def answer(value):
        def question(_parent, _title, text, *a, **k):
            asked.append(text)
            return value
        return question

    monkeypatch.setattr(QMessageBox, "question", answer(QMessageBox.StandardButton.No))
    panel.delete_button.click()
    assert asked == ["¿Borrar el traductor? Se volverá a descargar (88 MB) cuando una obra lo necesite."]
    assert order == [] and tools.manager.is_installed()

    monkeypatch.setattr(QMessageBox, "question", answer(QMessageBox.StandardButton.Yes))
    panel.delete_button.click()
    qtbot.waitUntil(lambda: panel.status_label.text().startswith("No instalado"), timeout=WAIT_MS)
    assert order == ["unload", "delete"]
    assert tools.manager.is_installed() is False


def test_panel_sees_download_started_elsewhere(qtbot, tmp_path, worker):
    import threading

    gate = threading.Event()

    async def handler(request):
        while not gate.is_set():
            await asyncio.sleep(0.01)
        return httpx.Response(200, content=make_zip(FILES))

    tools = _tools(tmp_path, handler)
    panel = _panel(qtbot, worker, tools)
    panel._poll.setInterval(50)
    panel.show()
    worker.submit(tools.manager.download())  # como la descarga automática del controlador
    qtbot.waitUntil(lambda: panel.status_label.text() == "Descargando…", timeout=WAIT_MS)
    assert panel.download_button.isHidden() and panel.delete_button.isHidden()
    gate.set()
    qtbot.waitUntil(lambda: panel.status_label.text().startswith("Instalado ("), timeout=WAIT_MS)


def test_poll_runs_only_while_panel_visible(qtbot, tmp_path, worker, monkeypatch):
    tools = _tools(tmp_path)
    panel = _panel(qtbot, worker, tools)
    assert not panel._poll.isActive()
    panel.show()
    assert panel._poll.isActive()
    panel.hide()
    assert not panel._poll.isActive()
    calls: list[int] = []
    monkeypatch.setattr(panel, "refresh", lambda: calls.append(1))
    panel._poll.setInterval(10)
    qtbot.wait(100)
    assert calls == []
