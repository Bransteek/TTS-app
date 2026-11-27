"""Utilidades de texto para la traducción: limpieza, frases y detección de idioma."""

import re
import unicodedata

ENGLISH_ABBREVIATIONS = {"mr", "mrs", "ms", "dr", "st", "jr", "sr", "vs", "etc", "prof", "mt", "no"}
MAX_WORDS_PER_PIECE = 120
DETECT_WORDS = 400
MIN_HITS = 8

EN_WORDS = frozenset(
    "the and of to in was that it with for as his her she they you not but had have this "
    "from by at be were which their there would could been would said what when who will "
    "them then than into out about him your our its over only after before because while "
    "these those where being did does just very some other more".split()
)
ES_WORDS = frozenset(
    "el los las del por con para una un su sus pero como más este esta esto ese esa ya "
    "fue era han había habían tenía sido muy también sin sobre entre cuando donde qué "
    "porque así ella ellos ellas nos les le lo se si mi tu todo todos hay está están "
    "estaba hacer después antes ahora aquí".split()
)

_BOUNDARY = re.compile(r"""([.!?…]["'”’)\]]*)\s+(?=["“‘'(]?[A-Z])""")
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
_OPEN_QUOTES = ("“", '"')
_CLOSE_QUOTES = ("”", '"')
_ANY_QUOTES = "“”\"«»‘’'"


def strip_format_chars(text: str) -> str:
    return "".join(ch for ch in text if unicodedata.category(ch) != "Cf")


def has_letters(text: str) -> bool:
    return any(ch.isalpha() for ch in text)


def _is_abbreviation(head: str) -> bool:
    last = head.split()[-1] if head.split() else ""
    bare = last.lstrip("“‘\"'(").rstrip(".")
    if not last.endswith("."):
        return False
    if bare.lower() in ENGLISH_ABBREVIATIONS:
        return True
    return len(bare) == 1 and bare.isupper()


def _cap_piece(sentence: str) -> list[str]:
    words = sentence.split()
    pieces: list[str] = []
    while len(words) > MAX_WORDS_PER_PIECE:
        cut = MAX_WORDS_PER_PIECE
        for i in range(MAX_WORDS_PER_PIECE - 1, 0, -1):
            if words[i].endswith((",", ";")):
                cut = i + 1
                break
        pieces.append(" ".join(words[:cut]))
        words = words[cut:]
    if words:
        pieces.append(" ".join(words))
    return pieces


def split_english(paragraph: str) -> list[str]:
    text = paragraph.strip()
    sentences: list[str] = []
    start = 0
    for m in _BOUNDARY.finditer(text):
        head = text[start : m.end(1)]
        if m.group(1).startswith(".") and _is_abbreviation(head):
            continue
        sentences.append(head)
        start = m.end()
    tail = text[start:]
    if tail.strip():
        sentences.append(tail)
    pieces: list[str] = []
    for sentence in sentences:
        sentence = sentence.strip()
        if len(sentence.split()) > MAX_WORDS_PER_PIECE:
            pieces.extend(_cap_piece(sentence))
        elif sentence:
            pieces.append(sentence)
    return pieces


def balance_quotes(source: str, output: str) -> str:
    src = source.strip()
    out = output
    if src.startswith(_OPEN_QUOTES) and not output.lstrip().startswith(tuple(_ANY_QUOTES)):
        lead = output[: len(output) - len(output.lstrip())]
        out = lead + src[0] + output.lstrip()
    if src.endswith(_CLOSE_QUOTES) and not out.rstrip().endswith(tuple(_ANY_QUOTES)):
        trail = out[len(out.rstrip()) :]
        out = out.rstrip() + src[-1] + trail
    if "“" in src and src.count("“") == src.count("”") and out.count("“") > out.count("”"):
        out = _close_last_quote(out)
    return out


def _close_last_quote(out: str) -> str:
    depth_open: list[int] = []
    for i, ch in enumerate(out):
        if ch == "“":
            depth_open.append(i)
        elif ch == "”" and depth_open:
            depth_open.pop()
    if not depth_open:
        return out
    start = depth_open[-1]
    for i in range(start + 1, len(out)):
        if out[i] in ",!?.…":
            return out[: i + 1] + "”" + out[i + 1 :]
    return out + "”"


def _hits(text: str) -> tuple[int, int]:
    """Palabras frecuentes en inglés y en español entre las primeras DETECT_WORDS."""
    words = [w.lower() for w in _WORD.findall(text)][:DETECT_WORDS]
    en = sum(1 for w in words if w in EN_WORDS)
    es = sum(1 for w in words if w in ES_WORDS)
    return en, es


def lean_language(text: str) -> str | None:
    """Indicio débil para textos donde `detect_language` no decide (un prólogo corto):
    "en" si hay alguna palabra frecuente inglesa y más que españolas; si no, None."""
    en, es = _hits(text)
    return "en" if en >= 1 and en > es else None


def detect_language(text: str) -> str | None:
    en, es = _hits(text)
    if en + es < MIN_HITS:
        return None
    ratio = en / (en + es)
    if ratio >= 0.7:
        return "en"
    if ratio <= 0.3:
        return "es"
    return None
