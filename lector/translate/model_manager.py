"""Descarga, instalación y borrado del modelo de traducción local (CTranslate2)."""
from __future__ import annotations

import asyncio
import os
import shutil
import stat
import threading
import zipfile
import zlib
from collections.abc import Callable
from pathlib import Path, PurePosixPath

import httpx

from ..errors import TRANSLATOR_DOWNLOAD_BROKEN, PageUnreachable, TranslationFailed

MODEL_URL = "https://argos-net.com/v1/translate-en_es-1_0.argosmodel"
ALLOWED_HOST = "argos-net.com"
MODEL_BYTES = 87_503_191
MAX_DOWNLOAD_BYTES = 200_000_000
MAX_EXTRACTED_BYTES = 400_000_000
MODEL_SUBDIR = "en_es"
TRANSLATE_MODELS_DIRNAME = "translate-models"

_PART_NAME = ".part-en_es.zip"
_TMP_NAME = ".tmp-en_es"
_TIMEOUT = httpx.Timeout(30.0, connect=15.0)
_REQUIRED = (("model", "model.bin"), ("sentencepiece.model",))


def _broken() -> TranslationFailed:
    return TranslationFailed(TRANSLATOR_DOWNLOAD_BROKEN)


class _Cancelled(Exception):
    """El hilo de extracción vio la señal de cancelación."""


def _allowed_host(host: str) -> bool:
    return host == ALLOWED_HOST or host.endswith("." + ALLOWED_HOST)


def _safe_member(name: str) -> PurePosixPath:
    """Devuelve la ruta del miembro o lanza si es absoluta o sale del destino."""
    if not name or "\\" in name or "\x00" in name or name.startswith("/"):
        raise _broken()
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or (path.parts and ":" in path.parts[0]):
        raise _broken()
    return path


class TranslationModelManager:
    def __init__(self, directory: Path, transport: httpx.AsyncBaseTransport | None = None):
        self.directory = Path(directory)
        self._transport = transport
        self._lock = asyncio.Lock()
        self._downloading = False

    @property
    def model_dir(self) -> Path:
        return self.directory / MODEL_SUBDIR

    @property
    def downloading(self) -> bool:
        """True mientras una descarga tiene el candado (la lee el hilo del trabajador)."""
        return self._downloading

    def is_installed(self) -> bool:
        return (self.model_dir / "model" / "model.bin").is_file() and (
            self.model_dir / "sentencepiece.model"
        ).is_file()

    def installed_bytes(self) -> int:
        if not self.model_dir.is_dir():
            return 0
        total = 0
        for p in self.model_dir.rglob("*"):
            try:
                if p.is_file():
                    total += p.stat().st_size
            except OSError:
                continue
        return total

    def delete(self) -> None:
        shutil.rmtree(self.model_dir, ignore_errors=True)

    async def remove(self) -> None:
        """Borra el modelo cuando no hay una descarga en curso (y bloquea las nuevas)."""
        async with self._lock:
            await asyncio.to_thread(self.delete)

    async def download(self, progress: Callable[[float], None] | None = None) -> None:
        async with self._lock:
            self._downloading = True
            try:
                await self._download_locked(progress)
            finally:
                self._downloading = False

    async def _download_locked(self, progress: Callable[[float], None] | None) -> None:
        if self.is_installed():
            if progress:
                progress(1.0)
            return
        part = self.directory / _PART_NAME
        tmp = self.directory / _TMP_NAME
        cancel = threading.Event()
        try:
            await self._fetch(part, progress)
            task = asyncio.ensure_future(asyncio.to_thread(self._install, part, tmp, cancel))
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                # El hilo no se puede cancelar: se le avisa y se espera a que
                # termine antes de limpiar y de soltar el candado.
                cancel.set()
                while not task.done():
                    try:
                        await asyncio.shield(task)
                    except BaseException:
                        pass
                raise
        finally:
            part.unlink(missing_ok=True)
            shutil.rmtree(tmp, ignore_errors=True)
        if progress:
            progress(1.0)

    async def _fetch(self, part: Path, progress) -> None:
        if httpx.URL(MODEL_URL).host != ALLOWED_HOST:
            raise ValueError("Host de descarga no permitido")
        try:
            async with httpx.AsyncClient(
                timeout=_TIMEOUT, follow_redirects=True, transport=self._transport
            ) as client:
                # Sin compresión: el tamaño anunciado y los bytes contados son los del cable.
                headers = {"Accept-Encoding": "identity"}
                async with client.stream("GET", MODEL_URL, headers=headers) as resp:
                    if resp.url.scheme != "https" or not _allowed_host(resp.url.host):
                        raise _broken()
                    if resp.status_code >= 500:
                        raise PageUnreachable()
                    if resp.status_code >= 400:
                        raise _broken()
                    try:
                        length = max(0, int(resp.headers.get("content-length") or 0))
                    except ValueError:
                        length = 0  # tamaño desconocido: el tope sigue valiendo
                    if length > MAX_DOWNLOAD_BYTES:
                        raise _broken()
                    total = length or MODEL_BYTES
                    encoding = resp.headers.get("content-encoding", "").strip().lower()
                    encoded = encoding not in ("", "identity")
                    got = decoded = 0
                    try:
                        self.directory.mkdir(parents=True, exist_ok=True)
                        fh = open(part, "wb")
                    except OSError as exc:
                        raise _broken() from exc
                    with fh:
                        async for data in resp.aiter_bytes(65536):
                            decoded += len(data)
                            # Se compara con length lo recibido por el cable: si el servidor
                            # comprimió pese a pedir «identity», los bytes sin descomprimir.
                            got = resp.num_bytes_downloaded if encoded else decoded
                            if max(got, decoded) > MAX_DOWNLOAD_BYTES:
                                raise _broken()
                            try:
                                fh.write(data)
                            except OSError as exc:
                                raise _broken() from exc
                            if progress:
                                progress(min(got / total, 0.99))
                    if length and got != length:
                        raise PageUnreachable()
        except httpx.HTTPError as exc:
            raise PageUnreachable() from exc

    def _install(self, part: Path, tmp: Path, cancel: threading.Event) -> None:
        try:
            shutil.rmtree(tmp, ignore_errors=True)
            tmp.mkdir(parents=True)
            with zipfile.ZipFile(part) as zf:
                self._extract(zf, tmp, cancel)
            if not all((tmp / MODEL_SUBDIR).joinpath(*req).is_file() for req in _REQUIRED):
                raise _broken()
            if cancel.is_set():
                raise _Cancelled()
            shutil.rmtree(self.model_dir, ignore_errors=True)
            os.replace(tmp / MODEL_SUBDIR, self.model_dir)
        except (
            zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, OSError
        ) as exc:
            raise _broken() from exc

    @staticmethod
    def _extract(zf: zipfile.ZipFile, tmp: Path, cancel: threading.Event) -> None:
        infos = zf.infolist()
        selected = []
        for info in infos:
            path = _safe_member(info.filename)  # se valida cada miembro, también los ignorados
            if stat.S_ISLNK(info.external_attr >> 16):
                raise _broken()
            parts = path.parts
            if not parts or parts[0] != MODEL_SUBDIR or info.is_dir():
                continue
            if len(parts) > 1 and parts[1] == "stanza":
                continue
            selected.append((info, path))
        if sum(i.file_size for i, _ in selected) > MAX_EXTRACTED_BYTES:
            raise _broken()
        written = 0
        root = tmp.resolve()
        for info, path in selected:
            if cancel.is_set():
                raise _Cancelled()
            dest = (tmp / Path(*path.parts)).resolve()
            if not dest.is_relative_to(root):
                raise _broken()
            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(dest, "wb") as out:
                while chunk := src.read(1 << 20):
                    if cancel.is_set():
                        raise _Cancelled()
                    written += len(chunk)
                    if written > MAX_EXTRACTED_BYTES:
                        raise _broken()
                    out.write(chunk)
