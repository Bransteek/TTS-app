from importlib import metadata

from lector.translate.text import (
    balance_quotes,
    detect_language,
    lean_language,
    has_letters,
    split_english,
    strip_format_chars,
)

EN_PARAGRAPH = (
    "The old man walked slowly down the road, and he was thinking about the "
    "days that had gone by. It was a cold morning and the wind was blowing "
    "from the north. She had told him that they would come back before the "
    "winter, but there was no sign of them, and the village was quiet. "
    "He did not know what to do with his hands, so he put them in his pockets."
)
ES_PARAGRAPH = (
    "El viejo caminaba despacio por el camino, y pensaba en los días que "
    "habían pasado. Era una mañana fría y el viento soplaba desde el norte. "
    "Ella le había dicho que volverían antes del invierno, pero no había "
    "señal de ellos, y el pueblo estaba tranquilo. No sabía qué hacer con "
    "las manos, así que las metió en los bolsillos de su abrigo."
)


def test_heavy_deps_installed():
    assert metadata.version("ctranslate2") == "4.9.1"
    assert metadata.version("sentencepiece") == "0.2.3"


def test_strip_format_chars():
    assert strip_format_chars("Hel​lo﻿ wor­ld⁠") == "Hello world"
    assert strip_format_chars("¿Qué tal?") == "¿Qué tal?"


def test_has_letters():
    assert has_letters("a1")
    assert not has_letters("***")


def test_split_english_abbreviations():
    assert split_english("Mr. Smith arrived. He sat down.") == [
        "Mr. Smith arrived.",
        "He sat down.",
    ]
    assert split_english("J. R. Tolkien wrote it. Fine.") == [
        "J. R. Tolkien wrote it.",
        "Fine.",
    ]


def test_split_english_dialogue():
    assert split_english("“Run!” she shouted. “Now!”") == [
        "“Run!” she shouted.",
        "“Now!”",
    ]


def test_split_english_caps_long_sentence():
    words = [f"w{i}," if i % 7 == 6 else f"w{i}" for i in range(300)]
    original = " ".join(words) + "."
    pieces = split_english(original.replace(" ", "  "))
    assert len(pieces) > 1
    assert all(len(p.split()) <= 120 for p in pieces)
    assert " ".join(pieces) == original


def test_balance_quotes():
    assert balance_quotes("“Wait.”", "Espera.”") == "“Espera.”"
    assert balance_quotes("“Wait.”", "“Espera.") == "“Espera.”"
    assert balance_quotes('"Hi."', "Hola.") == '"Hola."'
    assert balance_quotes("He left.", "Se fue.") == "Se fue."
    assert balance_quotes("“Go.”", "“Ve.”") == "“Ve.”"


def test_balance_quotes_closes_lost_quote():
    assert balance_quotes("“Let's go,” he said.", "“Vamos, dijo.") == "“Vamos,” dijo."
    assert balance_quotes("“Let's go,” he said.", "“Vamos,” dijo.") == "“Vamos,” dijo."
    assert balance_quotes("He said go.", "Dijo “vamos.") == "Dijo “vamos."


def test_detect_language():
    assert detect_language(EN_PARAGRAPH) == "en"
    assert detect_language(ES_PARAGRAPH) == "es"
    assert detect_language(ES_PARAGRAPH + " «Let's go», dijo.") == "es"
    assert detect_language("Hola. OK.") is None
    assert detect_language("***\n* * *") is None
    assert detect_language("") is None


def test_lean_language():
    assert detect_language("Prologue. The night was cold.") is None
    assert lean_language("Prologue. The night was cold.") == "en"
    assert lean_language("The man and the dog, el perro.") == "en"
    assert lean_language("El perro y the dog con el gato.") is None  # más españolas
    assert lean_language("Chapter 1 — Arthur") is None
    assert lean_language("Hola. OK.") is None
    assert lean_language("***\n* * *") is None
    assert lean_language("") is None
