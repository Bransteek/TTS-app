import asyncio
import io
import zipfile

import httpx
import pytest

from lector.errors import TRANSLATOR_DOWNLOAD_BROKEN, PageUnreachable, TranslationFailed
from lector.translate.model_manager import MAX_DOWNLOAD_BYTES, TranslationModelManager

FILES = {
    "en_es/model/model.bin": b"bin" * 100,
    "en_es/model/shared_vocabulary.txt": b"vocab",
    "en_es/sentencepiece.model": b"sp",
    "en_es/metadata.json": b"{}",
    "en_es/README.md": b"hi",
    "en_es/stanza/x.pt": b"stanza",
}


def make_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


@pytest.fixture
def package() -> bytes:
    return make_zip(FILES)


def manager_for(tmp_path, handler) -> TranslationModelManager:
    return TranslationModelManager(
        tmp_path / "translate-models", transport=httpx.MockTransport(handler)
    )


def ok(body: bytes):
    return lambda request: httpx.Response(200, content=body)


def leftovers(manager) -> list[str]:
    if not manager.directory.exists():
        return []
    return sorted(p.name for p in manager.directory.iterdir())


async def test_download_installs_model(tmp_path, package):
    manager = manager_for(tmp_path, ok(package))
    seen: list[float] = []
    await manager.download(seen.append)
    assert manager.is_installed()
    assert not (manager.model_dir / "stanza").exists()
    assert (manager.model_dir / "metadata.json").is_file()
    assert manager.installed_bytes() > 0
    assert seen == sorted(seen) and seen[-1] == 1.0
    assert leftovers(manager) == ["en_es"]


async def test_truncated_download_installs_nothing(tmp_path, package):
    cut = package[: int(len(package) * 0.99)]

    async def body():
        yield cut

    def handler(request):
        return httpx.Response(
            200, headers={"content-length": str(len(package))}, stream=_Stream(body())
        )

    manager = manager_for(tmp_path, handler)
    with pytest.raises(PageUnreachable) as info:
        await manager.download()
    assert info.value.recoverable is True
    assert not manager.is_installed()
    assert leftovers(manager) == []


class _Stream(httpx.AsyncByteStream):
    def __init__(self, gen):
        self._gen = gen

    async def __aiter__(self):
        async for chunk in self._gen:
            yield chunk


async def test_offline_is_recoverable(tmp_path):
    def handler(request):
        raise httpx.ConnectError("sin red")

    manager = manager_for(tmp_path, handler)
    with pytest.raises(PageUnreachable):
        await manager.download()
    assert leftovers(manager) == []


async def test_server_error_is_recoverable(tmp_path):
    manager = manager_for(tmp_path, lambda r: httpx.Response(503))
    with pytest.raises(PageUnreachable):
        await manager.download()


async def test_size_cap(tmp_path):
    def handler(request):
        return httpx.Response(
            200, headers={"content-length": str(MAX_DOWNLOAD_BYTES + 1)}, content=b"x"
        )

    manager = manager_for(tmp_path, handler)
    with pytest.raises(TranslationFailed):
        await manager.download()
    assert leftovers(manager) == []


async def test_incomplete_zip_rejected(tmp_path):
    files = {k: v for k, v in FILES.items() if k != "en_es/sentencepiece.model"}
    manager = manager_for(tmp_path, ok(make_zip(files)))
    with pytest.raises(TranslationFailed) as info:
        await manager.download()
    assert info.value.user_message == TRANSLATOR_DOWNLOAD_BROKEN
    assert not manager.is_installed()
    assert leftovers(manager) == []


async def test_garbage_zip_rejected(tmp_path):
    manager = manager_for(tmp_path, ok(b"esto no es un zip"))
    with pytest.raises(TranslationFailed) as info:
        await manager.download()
    assert info.value.user_message == TRANSLATOR_DOWNLOAD_BROKEN
    assert leftovers(manager) == []


async def test_zip_traversal_rejected(tmp_path):
    files = dict(FILES)
    files["en_es/../../evil.txt"] = b"x"
    manager = manager_for(tmp_path, ok(make_zip(files)))
    with pytest.raises(TranslationFailed):
        await manager.download()
    assert not (tmp_path / "evil.txt").exists()
    assert not (tmp_path / "translate-models" / "evil.txt").exists()
    assert leftovers(manager) == []


async def test_zip_absolute_path_rejected(tmp_path):
    files = dict(FILES)
    files["/abs/evil.txt"] = b"x"
    manager = manager_for(tmp_path, ok(make_zip(files)))
    with pytest.raises(TranslationFailed):
        await manager.download()
    assert leftovers(manager) == []


async def test_extracted_size_cap(tmp_path, monkeypatch):
    monkeypatch.setattr("lector.translate.model_manager.MAX_EXTRACTED_BYTES", 50)
    manager = manager_for(tmp_path, ok(make_zip(FILES)))
    with pytest.raises(TranslationFailed):
        await manager.download()
    assert leftovers(manager) == []


async def test_not_found_is_final(tmp_path):
    manager = manager_for(tmp_path, lambda r: httpx.Response(404))
    with pytest.raises(TranslationFailed):
        await manager.download()


async def test_insecure_final_url_rejected(tmp_path):
    def handler(request):
        if request.url.scheme == "https":
            return httpx.Response(302, headers={"location": "http://argos-net.com/m.zip"})
        return httpx.Response(200, content=b"x")

    manager = manager_for(tmp_path, handler)
    with pytest.raises(TranslationFailed):
        await manager.download()
    assert leftovers(manager) == []


async def test_concurrent_downloads_fetch_once(tmp_path, package):
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(200, content=package)

    manager = manager_for(tmp_path, handler)
    await asyncio.gather(manager.download(), manager.download())
    assert calls == 1
    assert manager.is_installed()


async def test_cancelled_download_leaves_nothing(tmp_path):
    started = asyncio.Event()

    async def handler(request):
        started.set()
        await asyncio.Event().wait()

    manager = manager_for(tmp_path, handler)
    task = asyncio.create_task(manager.download())
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert leftovers(manager) == []


async def test_delete_removes_model(tmp_path, package):
    manager = manager_for(tmp_path, ok(package))
    await manager.download()
    manager.delete()
    assert not manager.is_installed()
    assert manager.installed_bytes() == 0


async def test_cancel_during_extraction_waits_and_cleans(tmp_path, package, monkeypatch):
    import threading

    entered = threading.Event()
    finished = threading.Event()

    def slow_extract(zf, tmp, cancel):
        (tmp / "en_es").mkdir(parents=True, exist_ok=True)
        entered.set()
        try:
            while not cancel.wait(0.01):
                pass
            (tmp / "en_es" / "late.txt").write_bytes(b"x")  # sigue escribiendo tras cancelar
            raise RuntimeError("cancelado")
        finally:
            finished.set()

    monkeypatch.setattr(TranslationModelManager, "_extract", staticmethod(slow_extract))
    manager = manager_for(tmp_path, ok(package))
    task = asyncio.create_task(manager.download())
    while not entered.is_set():
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert finished.is_set()  # el hilo ya terminó cuando download() devolvió
    assert not manager.is_installed()
    assert leftovers(manager) == []


async def test_disk_write_error_is_final(tmp_path, package, monkeypatch):
    import builtins

    real_open = builtins.open

    def failing_open(file, *a, **k):
        if str(file).endswith(".part-en_es.zip"):
            raise OSError(28, "No space left on device")
        return real_open(file, *a, **k)

    monkeypatch.setattr("lector.translate.model_manager.open", failing_open, raising=False)
    manager = manager_for(tmp_path, ok(package))
    with pytest.raises(TranslationFailed) as info:
        await manager.download()
    assert info.value.recoverable is False
    assert leftovers(manager) == []


async def test_redirect_to_other_host_rejected(tmp_path, package):
    def handler(request):
        if request.url.host == "argos-net.com":
            return httpx.Response(302, headers={"location": "https://evil.example/m.zip"})
        return httpx.Response(200, content=package)

    manager = manager_for(tmp_path, handler)
    with pytest.raises(TranslationFailed):
        await manager.download()
    assert not manager.is_installed()


async def test_redirect_to_subdomain_allowed(tmp_path, package):
    def handler(request):
        if request.url.host == "argos-net.com":
            return httpx.Response(302, headers={"location": "https://cdn.argos-net.com/m.zip"})
        return httpx.Response(200, content=package)

    manager = manager_for(tmp_path, handler)
    await manager.download()
    assert manager.is_installed()


async def test_remove_waits_for_download(tmp_path, package):
    gate = asyncio.Event()
    started = asyncio.Event()

    async def handler(request):
        started.set()
        await gate.wait()
        return httpx.Response(200, content=package)

    manager = manager_for(tmp_path, handler)
    download = asyncio.create_task(manager.download())
    await started.wait()
    assert manager.downloading
    remove = asyncio.create_task(manager.remove())
    await asyncio.sleep(0.05)
    assert not remove.done()
    gate.set()
    await asyncio.gather(download, remove)
    assert not manager.is_installed() and not manager.downloading
    assert leftovers(manager) == []


async def test_download_waits_for_remove_then_reinstalls(tmp_path, package, monkeypatch):
    import threading

    manager = manager_for(tmp_path, ok(package))
    await manager.download()
    release = threading.Event()
    inside = threading.Event()
    real = manager.delete

    def slow_delete():
        inside.set()
        release.wait(2)
        real()

    monkeypatch.setattr(manager, "delete", slow_delete)
    remove = asyncio.create_task(manager.remove())
    await asyncio.to_thread(inside.wait, 2)
    download = asyncio.create_task(manager.download())
    await asyncio.sleep(0.05)
    assert not download.done() and not manager.downloading
    release.set()
    await asyncio.gather(remove, download)
    assert manager.is_installed()
    assert leftovers(manager) == ["en_es"]


async def test_gzip_encoded_download_installs(tmp_path, package):
    import gzip
    wire = gzip.compress(package)
    seen: list[str | None] = []

    def handler(request):
        seen.append(request.headers.get("accept-encoding"))
        async def body():  # por trozos, como llega de la red
            for i in range(0, len(wire), 100):
                yield wire[i:i + 100]

        return httpx.Response(
            200, headers={"content-encoding": "gzip", "content-length": str(len(wire))},
            stream=_Stream(body()),
        )

    manager = manager_for(tmp_path, handler)
    await asyncio.wait_for(manager.download(), 5)
    assert manager.is_installed()
    assert seen == ["identity"]


async def test_malformed_content_length_is_unknown(tmp_path, package):
    async def body():
        yield package

    def handler(request):
        return httpx.Response(200, headers={"content-length": "abc"}, stream=_Stream(body()))

    manager = manager_for(tmp_path, handler)
    await manager.download()
    assert manager.is_installed()
