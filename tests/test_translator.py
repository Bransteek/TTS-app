import asyncio
import threading
import time

import pytest

from lector.errors import TRANSLATOR_MISSING, TranslationFailed
from lector.translate.engine import LocalTranslator


class FakeModel:
    def __init__(self, fn=None, delay=0.0):
        self.fn = fn or (lambda s: "ES:" + s)
        self.delay = delay
        self.batches: list[list[str]] = []
        self.active = 0
        self.max_active = 0
        self._lock = threading.Lock()

    def translate_sentences(self, sentences):
        with self._lock:
            self.batches.append(list(sentences))
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            if self.delay:
                time.sleep(self.delay)
            return [self.fn(s) for s in sentences]
        finally:
            with self._lock:
                self.active -= 1


def make(model, tmp_path, **kw):
    loads = []

    def loader(path):
        loads.append(path)
        return model

    tr = LocalTranslator(tmp_path, loader=loader, **kw)
    return tr, loads


async def test_same_length_and_order(tmp_path):
    tr, _ = make(FakeModel(), tmp_path)
    out = await tr.translate_paragraphs(["One.", "Two.", "Three."])
    assert out == ["ES:One.", "ES:Two.", "ES:Three."]


async def test_blank_paragraphs_stay_blank(tmp_path):
    model = FakeModel()
    tr, _ = make(model, tmp_path)
    out = await tr.translate_paragraphs(["", "   ", "Hi."])
    assert out == ["", "", "ES:Hi."]
    assert [s for b in model.batches for s in b] == ["Hi."]


async def test_separators_not_sent_to_model(tmp_path):
    model = FakeModel()
    tr, loads = make(model, tmp_path)
    paras = ["***", "* * *", "◆◆◆"]
    assert await tr.translate_paragraphs(paras) == paras
    assert model.batches == []
    assert loads == []


async def test_sentences_joined_with_spaces(tmp_path):
    tr, _ = make(FakeModel(), tmp_path)
    assert await tr.translate_paragraphs(["He ran. She hid."]) == ["ES:He ran. ES:She hid."]


async def test_format_chars_removed_before_model(tmp_path):
    model = FakeModel()
    tr, _ = make(model, tmp_path)
    await tr.translate_paragraphs(["Hel​lo."])
    assert model.batches == [["Hello."]]


async def test_quotes_balanced(tmp_path):
    model = FakeModel(fn=lambda s: "ES:" + s.strip("“”"))
    tr, _ = make(model, tmp_path)
    assert await tr.translate_paragraphs(["“Wait.”"]) == ["“ES:Wait.”"]


async def test_batches_respect_size(tmp_path):
    model = FakeModel()
    tr, _ = make(model, tmp_path, batch_sentences=32)
    paras = [f"Sentence number {i}." for i in range(70)]
    await tr.translate_paragraphs(paras)
    assert [len(b) for b in model.batches] == [32, 32, 6]


async def test_lazy_load_once(tmp_path):
    tr, loads = make(FakeModel(), tmp_path)
    assert loads == []
    await tr.translate_paragraphs(["One."])
    await tr.translate_paragraphs(["Two."])
    assert len(loads) == 1
    tr.unload()
    await tr.translate_paragraphs(["Three."])
    assert len(loads) == 2


async def test_missing_model_files(tmp_path):
    tr = LocalTranslator(tmp_path)
    with pytest.raises(TranslationFailed) as exc:
        await tr.translate_paragraphs(["Hi."])
    assert exc.value.user_message == TRANSLATOR_MISSING


async def test_model_error_becomes_translation_failed(tmp_path):
    def boom(s):
        raise RuntimeError("boom")

    tr, _ = make(FakeModel(fn=boom), tmp_path)
    with pytest.raises(TranslationFailed) as exc:
        await tr.translate_paragraphs(["Hi."])
    assert exc.value.recoverable is False
    assert isinstance(exc.value.__cause__, RuntimeError)


async def test_never_two_at_once(tmp_path):
    model = FakeModel(delay=0.02)
    tr, _ = make(model, tmp_path)
    await asyncio.gather(tr.translate_paragraphs(["One."]), tr.translate_paragraphs(["Two."]))
    assert model.max_active == 1


async def test_cancel_stops_after_current_batch(tmp_path):
    model = FakeModel(delay=0.15)
    tr, _ = make(model, tmp_path, batch_sentences=1)
    task = asyncio.create_task(tr.translate_paragraphs(["One.", "Two.", "Three."]))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.4)
    assert len(model.batches) == 1


async def wait_for(cond, timeout=2.0):
    deadline = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < deadline, "no ocurrió a tiempo"
        await asyncio.sleep(0.01)


async def test_model_released_after_idle_and_reloaded(tmp_path):
    tr, loads = make(FakeModel(), tmp_path, idle_s=0.05)
    await tr.translate_paragraphs(["One."])
    assert tr.loaded
    await wait_for(lambda: not tr.loaded)
    assert await tr.translate_paragraphs(["Two."]) == ["ES:Two."]
    assert len(loads) == 2


async def test_model_not_released_between_batches(tmp_path):
    tr, loads = make(FakeModel(delay=0.1), tmp_path, idle_s=0.05, batch_sentences=1)
    out = await tr.translate_paragraphs(["One. Two. Three."])
    assert out == ["ES:One. ES:Two. ES:Three."]
    assert len(loads) == 1


async def test_model_kept_while_used_often(tmp_path):
    tr, loads = make(FakeModel(), tmp_path, idle_s=0.3)
    for _ in range(5):
        await tr.translate_paragraphs(["Again."])
        await asyncio.sleep(0.1)
    assert tr.loaded and len(loads) == 1
