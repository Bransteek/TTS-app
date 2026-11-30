"""Motor de traducción local inglés→español con CTranslate2."""
from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from ..errors import TRANSLATOR_MISSING, TranslationFailed
from ..idle import IdleRelease
from .text import balance_quotes, has_letters, split_english, strip_format_chars

log = logging.getLogger(__name__)

# Sin traducir durante este tiempo, el modelo (~365 MB) se suelta. Recargarlo tarda
# ~1 s y ocurre mientras suena el capítulo anterior.
IDLE_RELEASE_S = 120.0


class Translator(Protocol):
    async def translate_paragraphs(self, paragraphs: list[str]) -> list[str]:
        """Misma longitud y orden que la entrada; `""` da `""`."""
        ...


class SentenceModel(Protocol):
    def translate_sentences(self, sentences: list[str]) -> list[str]:
        """Síncrono: se ejecuta en un hilo."""
        ...


class _Ct2Model:
    def __init__(self, sp, translator):
        self._sp = sp
        self._tr = translator

    def translate_sentences(self, sentences: list[str]) -> list[str]:
        results = self._tr.translate_batch(
            [self._sp.encode(s, out_type=str) for s in sentences],
            beam_size=2,
            max_decoding_length=256,
        )
        return [self._sp.decode(r.hypotheses[0]) for r in results]


def load_ct2_model(model_dir: Path) -> SentenceModel:
    sp_path = model_dir / "sentencepiece.model"
    if not (model_dir / "model" / "model.bin").is_file() or not sp_path.is_file():
        raise TranslationFailed(TRANSLATOR_MISSING)
    import ctranslate2
    import sentencepiece as spm

    sp = spm.SentencePieceProcessor(model_file=str(sp_path))
    translator = ctranslate2.Translator(
        str(model_dir / "model"), device="cpu", inter_threads=1, intra_threads=2
    )
    return _Ct2Model(sp, translator)


class LocalTranslator:
    def __init__(
        self,
        model_dir: Path,
        loader: Callable[[Path], SentenceModel] = load_ct2_model,
        batch_sentences: int = 32,
        idle_s: float = IDLE_RELEASE_S,
    ):
        self._dir = model_dir
        self._loader = loader
        self._batch = max(1, batch_sentences)
        self._model: SentenceModel | None = None
        # threading.Lock y no asyncio.Lock: si la espera se cancela, el hilo sigue
        # trabajando y el candado debe seguir tomado hasta que termine.
        self._lock = threading.Lock()
        self._idle = IdleRelease(idle_s, self._release_if_idle)

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def unload(self) -> None:
        self._idle.cancel()
        with self._lock:
            self._model = None

    def _release_if_idle(self) -> None:
        with self._lock:
            if self._model is not None and self._idle.expired():
                self._model = None
                log.info("Traductor liberado de la memoria por inactividad")

    def _run_batch(self, sentences: list[str]) -> list[str]:
        with self._lock:
            try:
                if self._model is None:
                    self._model = self._loader(self._dir)
                out = self._model.translate_sentences(sentences)
            except TranslationFailed:
                raise
            except Exception as exc:
                raise TranslationFailed() from exc
            finally:
                if self._model is not None:
                    self._idle.touch()
        if len(out) != len(sentences):
            raise TranslationFailed()
        return out

    async def translate_paragraphs(self, paragraphs: list[str]) -> list[str]:
        # plan[i] = piezas del párrafo i; todo = las que van al modelo, en orden
        plan: list[list[str]] = []
        todo: list[str] = []
        for para in paragraphs:
            clean = strip_format_chars(para).strip()
            parts = split_english(clean) if clean else []
            plan.append(parts)
            todo.extend(p for p in parts if has_letters(p))

        translated: list[str] = []
        for i in range(0, len(todo), self._batch):
            translated.extend(await asyncio.to_thread(self._run_batch, todo[i : i + self._batch]))

        it = iter(translated)
        result: list[str] = []
        for parts in plan:
            out_parts = [
                balance_quotes(p, next(it)) if has_letters(p) else p for p in parts
            ]
            result.append(" ".join(out_parts))
        return result
