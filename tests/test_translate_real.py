import asyncio

import pytest

from lector import paths
from lector.translate.engine import LocalTranslator

MODEL_DIR = paths.data_dir() / "translate-models" / "en_es"

pytestmark = pytest.mark.skipif(
    not (MODEL_DIR / "model" / "model.bin").is_file(),
    reason="modelo de traducción no instalado",
)


async def test_real_translation():
    tr = LocalTranslator(MODEL_DIR)
    try:
        out = await tr.translate_paragraphs(["He opened the door."])
    finally:
        tr.unload()
    assert "puerta" in out[0]


async def test_real_quotes_kept():
    tr = LocalTranslator(MODEL_DIR)
    try:
        out = await tr.translate_paragraphs(["“Let's go,” he said."])
    finally:
        tr.unload()
    assert out[0].startswith("“")
    assert out[0].count("“") == out[0].count("”")
