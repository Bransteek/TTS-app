# Traducción local inglés→español — Plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objetivo:** Leer en español, con las voces actuales, novelas en inglés de cualquier fuente (web, EPUB, PDF y texto pegado), traduciéndolas en el propio equipo y sin cortar la lectura continua.

**Arquitectura:**
- Paquete nuevo `lector/translate/`: utilidades de texto (limpieza, frases en inglés, comillas, idioma), `LocalTranslator` (CTranslate2 + SentencePiece en CPU, 2 hilos), `TranslationModelManager` (descarga del modelo Argos en→es) y `localize(chapter, translator)`, que devuelve el capítulo reconstruido en español.
- El `ChapterNavigator` aplica `localize` en un único punto (`_admit`) antes de su caché, en los tres caminos (`_load_once`, texto guardado, `_reload`). Se guarda siempre el original. El navegador tiene un modo fijo: cambiar el modo lo rehace.
- El `ReadingController` decide el modo por obra (marca de tres valores en `documents`), detecta el idioma en el productor que lanza `play()`, descarga el modelo si falta (estado LOADING con texto de actividad) y convierte `TranslationFailed` en pausa con aviso (`_End(hold=True)`).

**Stack técnico:** lo existente (Python 3.12, PySide6 6.12.0, httpx 0.28.1, SQLite) más `ctranslate2==4.9.1` y `sentencepiece==0.2.3`.

**Spec:** `docs/superpowers/specs/2026-11-27-traduccion-local-design.md` (manda). Léelo antes de cada tarea; las decisiones marcadas como del usuario o del asistente no se reabren.

## Restricciones globales

- **Dependencias:** añadir a `requirements.txt` exactamente `ctranslate2==4.9.1` y `sentencepiece==0.2.3`. Se importan **solo** dentro de `load_ct2_model` (carga perezosa): ni el arranque de la app ni las pruebas unitarias los importan.
- **Modelo:** URL fija `https://argos-net.com/v1/translate-en_es-1_0.argosmodel` (87 503 191 bytes, zip con carpeta raíz `en_es/`). Host permitido: `argos-net.com`. Tope de descarga `200_000_000` bytes. Instalado en `<carpeta de datos>/translate-models/en_es/` (junto a `piper-voices/`). Necesita `model/model.bin` y `sentencepiece.model`; `stanza/` no se extrae.
- **Inferencia:** `ctranslate2.Translator(<en_es>/model, device="cpu", inter_threads=1, intra_threads=2)`; `translate_batch(..., beam_size=2, max_decoding_length=256)`. Nada de GPU. Nunca dos traducciones a la vez en el proceso.
- **Hilos:** el controlador y el navegador viven en el bucle asyncio del trabajador; el trabajo de CTranslate2, el zip y los borrados van a `asyncio.to_thread`.
- **Nunca se lee inglés con voz española** cuando la obra está marcada para traducir: si la traducción falla, pausa con aviso; si falta el modelo, se descarga (o se espera la red).
- **Se guarda el original**, nunca la traducción (`ChapterRepo.save` recibe el capítulo de la fuente).
- **Texto visible** en español y no técnico. Textos fijos de este plan (se copian tal cual):
  - Actividad: `TRANSLATING = "Traduciendo…"`, `TRANSLATOR_DOWNLOADING = "Descargando el traductor… {percent} %"`.
  - Ventana: `TRANSLATED_BADGE = "Traducido del inglés"`, `TRANSLATE_TOGGLE = "Leer traducido al español"`, botón `"Pegar texto…"`, pestaña `"Traducción"`.
  - Errores: ver Task 2.
- **Pruebas sin red y sin el modelo real:** traductor falso (`FakeTranslator`) y modelos falsos (`FakeTranslationModels`) en `tests/fakes.py`; las descargas usan `httpx.MockTransport`. Las pruebas con el modelo real se saltan si no está en la carpeta de datos de la app.
- **Ejecutar pruebas:** `/Users/brandon/Documents/personal/tts-app/.venv/bin/python -m pytest -q -p no:cacheprovider` (hoy pasan 869). Cada tarea termina con la suite completa en verde.
- **Commits:** uno por tarea, mensaje en español en imperativo, terminado en la línea `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Sin `git push`. Rama `feature/traduccion-local`.

## Foco de revisión

Entradas que el diseño implica y que es más probable que fallen en uso real. Cada una tiene su prueba en la tarea indicada.

1. **Capítulo vacío o que la traducción deja vacío** (sin párrafos, o párrafos que vuelven `""`). `localize` no debe romperse ni desalinear páginas; la lectura pasa al siguiente como hoy. *(Task 4, `test_localize_empty_chapter` y `test_localize_drops_empty_translations_keeps_pages`; Task 2, `test_blank_paragraphs_stay_blank`)*
2. **Capítulo solo de separadores «***»** (también como primer capítulo de una obra sin decidir). No se envía nada al modelo, el «***» queda igual y la detección **no** guarda «no»: sigue sin decidir y decide con el siguiente capítulo que tenga texto. *(Task 2, `test_separators_not_sent_to_model`; Task 8, `test_separator_only_first_chapter_decides_on_next`)*
3. **Cambiar la marca a mitad de lectura mientras la precarga está traduciendo.** Se rehace el navegador, la precarga vieja se cancela, nunca hay dos traducciones a la vez y no se cuela un capítulo del modo anterior. *(Task 10, `test_toggle_while_prefetch_translating`)*
4. **El modelo se borra a mitad de sesión** (desde Configuración). El capítulo siguiente no se lee en inglés: pausa con aviso, y «Reanudar» vuelve a descargar y sigue en español. *(Task 9, `test_model_deleted_mid_session`)*
5. **Descarga cortada al 99 %.** No queda nada instalado ni restos temporales; el controlador espera la red y reintenta desde cero. *(Task 3, `test_truncated_download_installs_nothing`; Task 8, `test_download_cut_at_99_retries_and_reads`)*

---

## Estructura de archivos

```
requirements.txt                          # + ctranslate2, sentencepiece (Task 1)
lector/
  errors.py                               # + TranslationFailed y textos (Task 2)
  models.py                               # + SourceKind.TEXT (Task 5), Chapter.translated (Task 4)
  translate/
    __init__.py                           # TranslationTools (Task 3)
    text.py                               # limpieza Cf, frases en inglés, comillas, idioma (Task 1)
    engine.py                             # Translator, SentenceModel, load_ct2_model, LocalTranslator (Task 2)
    model_manager.py                      # TranslationModelManager (Task 3)
    localize.py                           # localize(chapter, translator) (Task 4)
  content/pasted_text.py                  # make_pasted_document, PastedTextSource (Task 11)
  persistence/database.py                 # migraciones con PRAGMA user_version (Task 5)
  persistence/repositories.py             # marca por documento, modo del progreso, purga (Task 5)
  services/progress_writer.py             # make_record(translated=) (Task 5)
  services/navigator.py                   # localize en _admit, adopt, run_waiting, on_translating (Task 6)
  services/reading_controller.py          # modo, detección, descarga, pausa, cambio de marca, texto (Tasks 7–11)
  services/worker.py                      # activity_sig (Task 8)
  services/app_builder.py, ui/app.py      # montaje (Task 14)
  ui/main_window.py, ui/open_flow.py      # insignia, interruptor, actividad, «Pegar texto…» (Task 12)
  ui/paste_dialog.py                      # diálogo de texto pegado (Task 12)
  ui/translation_setup.py                 # pestaña «Traducción» (Task 13)
  ui/settings_dialog.py, ui/history_dialog.py, ui/tray.py
tests/
  fakes.py                                # + FakeTranslator, FakeTranslationModels (Tasks 2–3)
  controller_rig.py                       # + translator/translation_models, on_activity (Tasks 7–8)
  test_translate_text.py, test_translator.py, test_translate_real.py, test_translation_models.py,
  test_localize.py, test_migrations.py, test_navigator_translation.py,
  test_controller_translation.py, test_pasted_text.py, test_translation_ui.py
```

---

### Task 1: Dependencias y utilidades de texto

**Archivos:**
- Modificar: `requirements.txt`.
- Crear: `lector/translate/__init__.py` (vacío por ahora), `lector/translate/text.py`.
- Pruebas: `tests/test_translate_text.py`.

**Interfaces:**
- **Consume:** nada nuevo.
- **Produce** en `lector/translate/text.py`:
  - `strip_format_chars(text: str) -> str`: quita todo carácter con `unicodedata.category(ch) == "Cf"`.
  - `has_letters(text: str) -> bool`: `any(ch.isalpha() for ch in text)`.
  - `split_english(paragraph: str) -> list[str]`: frases de un párrafo en inglés, sin espacios en los extremos. Corta tras `.`, `!`, `?`, `…` (con comillas o paréntesis de cierre opcionales) cuando sigue espacio y mayúscula o comilla de apertura. No corta tras `ENGLISH_ABBREVIATIONS = {"mr", "mrs", "ms", "dr", "st", "jr", "sr", "vs", "etc", "prof", "mt", "no"}` ni tras una inicial (`J. R.`). Una pieza de más de `MAX_WORDS_PER_PIECE = 120` palabras se parte en la última `,` o `;` antes del límite (o en un espacio): el modelo corta a 256 tokens.
  - `balance_quotes(source: str, output: str) -> str`: si `source.lstrip()` empieza por `“` o `"` y `output.lstrip()` no empieza por ninguna comilla, antepone la misma comilla; si `source.rstrip()` termina en `”` o `"` y `output.rstrip()` no termina en comilla, la añade al final. En cualquier otro caso devuelve `output` igual.
  - `detect_language(text: str) -> str | None`: `"en"`, `"es"` o `None` (sin pruebas suficientes). Mira las primeras `DETECT_WORDS = 400` palabras (minúsculas, solo letras) y cuenta palabras frecuentes de `EN_WORDS` y `ES_WORDS` (listas sin palabras ambiguas entre idiomas: nada de `a`, `no`, `me`, `he`). Con menos de `MIN_HITS = 8` aciertos, `None`; si la proporción inglesa `en/(en+es) >= 0.7`, `"en"`; si `<= 0.3`, `"es"`; si no, `None`.

- [ ] **Paso 1:** Añadir `ctranslate2==4.9.1` y `sentencepiece==0.2.3` a `requirements.txt` e instalar con `.venv/bin/pip install -r requirements.txt`. Esperado: sin errores.
- [ ] **Paso 2:** Escribir las pruebas que deben fallar:
  - `test_heavy_deps_installed`: `importlib.import_module("ctranslate2").__version__ == "4.9.1"` y `import sentencepiece` funciona.
  - `test_strip_format_chars`: `"Hel​lo﻿ wor­ld⁠"` da `"Hello world"`; `"¿Qué tal?"` queda igual.
  - `test_split_english_abbreviations`: `"Mr. Smith arrived. He sat down."` da `["Mr. Smith arrived.", "He sat down."]`.
  - `test_split_english_dialogue`: `"“Run!” she shouted. “Now!”"` da `["“Run!” she shouted.", "“Now!”"]`.
  - `test_split_english_caps_long_sentence`: una frase de 300 palabras con comas da piezas de ≤ 120 palabras cuyo `" ".join` es el original con los espacios normalizados.
  - `test_balance_quotes`: `("“Wait.”", "Espera.”")` → `"“Espera.”"`; `("“Wait.”", "“Espera.")` → `"“Espera.”"`; `('"Hi."', "Hola.")` → `'"Hola."'`; `("He left.", "Se fue.")` → `"Se fue."`; `("“Go.”", "“Ve.”")` queda igual.
  - `test_detect_language`: un párrafo inglés de ~60 palabras → `"en"`; uno español de ~60 → `"es"`; un párrafo español con una cita inglesa corta (`"«Let's go», dijo…"`) → `"es"`; `"Hola. OK."` → `None`; `"***\n* * *"` → `None`; `""` → `None`.
- [ ] **Paso 3:** Ejecutar `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_translate_text.py`. Esperado: FAIL (`ModuleNotFoundError: lector.translate.text`).
- [ ] **Paso 4:** Implementar `lector/translate/text.py` con expresiones regulares (sin NLP), siguiendo las reglas de arriba.
- [ ] **Paso 5:** Ejecutar esas pruebas y después la suite completa. Esperado: PASS.
- [ ] **Paso 6:** Commit `"Añadir dependencias y utilidades de texto para traducir"`.

### Task 2: Motor de traducción local

**Archivos:**
- Modificar: `lector/errors.py`, `tests/fakes.py`, `tests/test_models_errors.py` (añadir la clase nueva a su lista).
- Crear: `lector/translate/engine.py`.
- Pruebas: `tests/test_translator.py`, `tests/test_translate_real.py`.

**Interfaces:**
- **Consume:** `strip_format_chars`, `has_letters`, `split_english`, `balance_quotes` (Task 1).
- **Produce** en `lector/errors.py`:
  - `class TranslationFailed(LectorError)`: `recoverable = False`; `user_message = "No se pudo traducir el capítulo. La lectura quedó en pausa; pulsa «Reanudar» para intentarlo de nuevo."`.
  - `TRANSLATOR_MISSING = "Falta el traductor. Pulsa «Reanudar» para descargarlo de nuevo."` y `TRANSLATOR_DOWNLOAD_BROKEN = "La descarga del traductor llegó dañada. Pulsa «Reanudar» para volver a intentarlo."` (se usan como `TranslationFailed(TRANSLATOR_MISSING)`).
- **Produce** en `lector/translate/engine.py`:
  - `class Translator(Protocol)`: `async def translate_paragraphs(self, paragraphs: list[str]) -> list[str]` (misma longitud y orden; `""` → `""`).
  - `class SentenceModel(Protocol)`: `def translate_sentences(self, sentences: list[str]) -> list[str]` (síncrono; corre en un hilo).
  - `load_ct2_model(model_dir: Path) -> SentenceModel`: importa `ctranslate2` y `sentencepiece` aquí dentro. Usa `model_dir/"sentencepiece.model"` y `model_dir/"model"` con los parámetros de las restricciones globales; `encode(s, out_type=str)` → `translate_batch` → `decode(r.hypotheses[0])` (como el script de la prueba).
  - `class LocalTranslator` (cumple `Translator`):
    - `__init__(self, model_dir: Path, loader: Callable[[Path], SentenceModel] = load_ct2_model, batch_sentences: int = 32)`. No carga nada al construirse.
    - `async translate_paragraphs(...)`: por párrafo, `strip_format_chars` + `strip`; vacío → `""`. Parte con `split_english`; las piezas sin letras (`has_letters` falso) se copian tal cual. Las demás van al modelo en lotes de como mucho `batch_sentences`, **cada lote en su propio `asyncio.to_thread`**. A cada salida se le aplica `balance_quotes(pieza, salida)`; las piezas de un párrafo se unen con `" "`.
    - Serialización: un `threading.Lock` dentro del hilo (no un `asyncio.Lock`: una espera cancelada suelta el candado asyncio mientras el hilo sigue). Carga perezosa del modelo bajo ese candado; si faltan `model/model.bin` o `sentencepiece.model`, `TranslationFailed(TRANSLATOR_MISSING)`.
    - Cualquier otra excepción del cargador o del modelo sale como `TranslationFailed()` encadenada.
    - `def unload(self) -> None`: bajo el candado, suelta el modelo; la siguiente llamada lo vuelve a cargar.
- **Produce** en `tests/fakes.py`:
  - `class FakeTranslator`: `__init__(self, fn: Callable[[str], str] = str.upper, gate: asyncio.Event | None = None, failures: list[Exception] | None = None)`; atributos `calls: list[list[str]]`, `active: int`, `max_active: int`. Cada llamada anota la entrada, espera `gate` si lo hay (se lee en cada llamada: una prueba puede ponerlo después), lanza el siguiente de `failures` si queda y devuelve `[fn(p) if p else "" for p in paragraphs]`. Una excepción que lance `fn` sale tal cual: así una prueba hace fallar siempre un capítulo concreto (la precarga no «gasta» el fallo).

- [ ] **Paso 1:** Escribir las pruebas que deben fallar en `tests/test_translator.py`, con un `SentenceModel` falso (`translate_sentences` devuelve `"ES:" + s` y anota cada lote y la concurrencia):
  - `test_same_length_and_order`: 3 párrafos dan 3 salidas en orden.
  - `test_blank_paragraphs_stay_blank`: `["", "   ", "Hi."]` da `["", "", "ES:Hi."]` y el modelo solo ve `["Hi."]`.
  - `test_separators_not_sent_to_model`: `["***", "* * *", "◆◆◆"]` vuelve igual y el modelo no recibe ninguna llamada (ni se carga).
  - `test_sentences_joined_with_spaces`: `"He ran. She hid."` da `"ES:He ran. ES:She hid."`.
  - `test_format_chars_removed_before_model`: la entrada `"Hel​lo."` llega al modelo como `"Hello."`.
  - `test_quotes_balanced`: con un modelo que quita las comillas, `"“Wait.”"` da `"“ES:Wait.”"`.
  - `test_batches_respect_size`: 70 frases con `batch_sentences=32` dan lotes de 32, 32 y 6.
  - `test_lazy_load_once`: el cargador se llama una sola vez en dos traducciones; `unload()` hace que se llame otra vez.
  - `test_missing_model_files`: con una carpeta vacía y el cargador real sin tocar, lanza `TranslationFailed` con `user_message == TRANSLATOR_MISSING`.
  - `test_model_error_becomes_translation_failed`: un modelo que lanza `RuntimeError` da `TranslationFailed`, `recoverable is False`.
  - `test_never_two_at_once`: dos `translate_paragraphs` lanzados con `asyncio.gather` (el modelo duerme 20 ms con `time.sleep`) dejan la concurrencia máxima del modelo en 1.
  - `test_cancel_stops_after_current_batch`: se cancela la tarea durante el primer lote de 3; tras esperar, el modelo recibió 1 lote, no 3.
- [ ] **Paso 2:** Escribir `tests/test_translate_real.py` con `pytestmark = pytest.mark.skipif(not (paths.data_dir() / "translate-models" / "en_es" / "model" / "model.bin").is_file(), reason="modelo de traducción no instalado")`:
  - `test_real_translation`: `"He opened the door."` da un texto que contiene `"puerta"`.
  - `test_real_quotes_kept`: `"“Let's go,” he said."` da un texto que empieza por `“`.
- [ ] **Paso 3:** Ejecutar `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_translator.py tests/test_translate_real.py`. Esperado: FAIL en `test_translator.py`; las reales, SKIP (o FAIL si el modelo está instalado).
- [ ] **Paso 4:** Implementar `TranslationFailed` y los textos en `errors.py`, `engine.py` y `FakeTranslator`; añadir `TranslationFailed` a la lista de `tests/test_models_errors.py`.
- [ ] **Paso 5:** Ejecutar la suite completa. Esperado: PASS (las reales, SKIP si no hay modelo).
- [ ] **Paso 6:** Commit `"Añadir el traductor local con CTranslate2"`.

### Task 3: Gestor del modelo de traducción

**Archivos:**
- Crear: `lector/translate/model_manager.py`.
- Modificar: `lector/translate/__init__.py`, `tests/fakes.py`.
- Pruebas: `tests/test_translation_models.py`.

**Interfaces:**
- **Consume:** `PageUnreachable`, `TranslationFailed`, `TRANSLATOR_DOWNLOAD_BROKEN` (Task 2).
- **Produce** en `lector/translate/model_manager.py`:
  - Constantes: `MODEL_URL = "https://argos-net.com/v1/translate-en_es-1_0.argosmodel"`, `ALLOWED_HOST = "argos-net.com"`, `MODEL_BYTES = 87_503_191`, `MAX_DOWNLOAD_BYTES = 200_000_000`, `MAX_EXTRACTED_BYTES = 400_000_000`, `MODEL_SUBDIR = "en_es"`, `TRANSLATE_MODELS_DIRNAME = "translate-models"`.
  - `class TranslationModelManager`:
    - `__init__(self, directory: Path, transport: httpx.AsyncBaseTransport | None = None)`; `directory` es `<datos>/translate-models`.
    - `model_dir: Path` (propiedad) = `directory / "en_es"`.
    - `is_installed(self) -> bool`: existen `model_dir/"model"/"model.bin"` y `model_dir/"sentencepiece.model"`.
    - `installed_bytes(self) -> int`: suma de tamaños bajo `model_dir` (0 si no está).
    - `async download(self, progress: Callable[[float], None] | None = None) -> None`: los llamadores se ponen en fila con un `asyncio.Lock`; el que entra con el modelo ya instalado vuelve en el acto (con `progress(1.0)`). Descarga en *streaming* con httpx (`follow_redirects=True`, sin `SafeFetcher`) a `directory/".part-en_es.zip"`, comprueba `ALLOWED_HOST` antes de pedir y `https` en la URL final, informa `progress(min(got/total, 0.99))` (con `total` = `content-length` o `MODEL_BYTES`) y al final `progress(1.0)`.
      - Red caída, *timeout*, 5xx o cuerpo más corto que `content-length` → `PageUnreachable()` (recuperable).
      - 4xx, más de `MAX_DOWNLOAD_BYTES` (por cabecera o al leer), zip ilegible, miembros con `..` o ruta absoluta, más de `MAX_EXTRACTED_BYTES` descomprimidos, o faltan los dos archivos necesarios → `TranslationFailed(TRANSLATOR_DOWNLOAD_BROKEN)`.
      - Extrae en un hilo solo los miembros bajo `en_es/` que no estén bajo `en_es/stanza/`, a `directory/".tmp-en_es"`. Verifica los archivos necesarios, borra el `en_es` anterior si lo hay y hace `os.replace` al final.
      - En **cualquier** salida (error o cancelación) borra `.part-en_es.zip` y `.tmp-en_es`.
    - `def delete(self) -> None`: borra `model_dir` (síncrono; se llama en un hilo).
- **Produce** en `lector/translate/__init__.py`: `@dataclass class TranslationTools: manager: TranslationModelManager; translator: LocalTranslator` (lo que la app monta una vez y comparten controlador, ventana y configuración).
- **Produce** en `tests/fakes.py`:
  - `class FakeTranslationModels`: `__init__(self, installed: bool = True, failures: list[Exception] | None = None, gate: asyncio.Event | None = None)`; atributos `installed`, `downloads: int`. `is_installed()` devuelve `installed`. `download(progress)` suma 1 a `downloads`, llama `progress(0.5)`, espera `gate`, lanza el siguiente de `failures` si queda y, si no, pone `installed = True` y llama `progress(1.0)`.

- [ ] **Paso 1:** Escribir las pruebas que deben fallar. Un *fixture* construye en memoria con `zipfile` un paquete con `en_es/model/model.bin`, `en_es/model/shared_vocabulary.txt`, `en_es/sentencepiece.model`, `en_es/metadata.json`, `en_es/README.md` y `en_es/stanza/x.pt`; el transporte es `httpx.MockTransport`:
  - `test_download_installs_model`: tras `download`, `is_installed()` es verdadero, no existe `model_dir/"stanza"`, los avisos de progreso crecen y el último es `1.0`.
  - `test_truncated_download_installs_nothing`: la respuesta anuncia `content-length` completo y entrega solo el 99 % (con `stream=`, un iterador asíncrono). Lanza `PageUnreachable` con `recoverable is True`, `is_installed()` es falso y en `directory` no queda ni `.part-en_es.zip` ni `.tmp-en_es` ni `en_es`.
  - `test_offline_is_recoverable`: el transporte lanza `httpx.ConnectError` → `PageUnreachable`.
  - `test_size_cap`: `content-length: 200000001` → `TranslationFailed` sin escribir nada.
  - `test_incomplete_zip_rejected`: un zip sin `sentencepiece.model` → `TranslationFailed` con `TRANSLATOR_DOWNLOAD_BROKEN` y sin instalar nada.
  - `test_zip_traversal_rejected`: un miembro `en_es/../../evil.txt` → `TranslationFailed` y no se crea `evil.txt`.
  - `test_not_found_is_final`: un 404 → `TranslationFailed`.
  - `test_concurrent_downloads_fetch_once`: dos `download` con `asyncio.gather` hacen una sola petición al transporte.
  - `test_cancelled_download_leaves_nothing`: un transporte que se queda esperando; se cancela la tarea → sin restos en `directory`.
  - `test_delete_removes_model`: tras `delete()`, `is_installed()` es falso e `installed_bytes() == 0`.
- [ ] **Paso 2:** Ejecutar `tests/test_translation_models.py`. Esperado: FAIL.
- [ ] **Paso 3:** Implementar `TranslationModelManager` (mismo enfoque que `PiperModelManager._fetch_all` en `lector/tts/piper_engine.py`) y `FakeTranslationModels`.
- [ ] **Paso 4:** Ejecutar la suite completa. Esperado: PASS.
- [ ] **Paso 5:** Commit `"Añadir la descarga del modelo de traducción"`.

### Task 4: `localize` y capítulos traducidos

**Archivos:**
- Modificar: `lector/models.py`.
- Crear: `lector/translate/localize.py`.
- Pruebas: `tests/test_localize.py`.

**Interfaces:**
- **Consume:** `Translator` (Task 2), `build_chapter_text` (existente).
- **Produce:**
  - `Chapter.translated: bool = field(default=False, compare=False)` (último campo de `Chapter`).
  - `async localize(chapter: Chapter, translator: Translator) -> Chapter` en `lector/translate/localize.py`. Hace **una** llamada `translator.translate_paragraphs([p.text for p in chapter.paragraphs] + [chapter.title])` y reconstruye con `build_chapter_text([(texto, p.page) ...])`, conservando la página de cada párrafo. Devuelve un `Chapter` nuevo con el mismo `ref` (su título no cambia), `title` traducido (o el original si vuelve vacío), los mismos `next_ref` y `prev_ref`, una copia de `next_candidates` y `translated=True`. No modifica el capítulo de entrada.

- [ ] **Paso 1:** Escribir las pruebas que deben fallar (con `FakeTranslator`):
  - `test_localize_rebuilds_offsets`: el resultado tiene `text` en mayúsculas, `translated is True` y cumple `chapter.text[s.start:s.end] == s.text` para cada frase.
  - `test_localize_keeps_navigation`: `ref`, `next_ref`, `prev_ref` y `next_candidates` iguales a los del original; `ref.title` sin traducir; `title` traducido.
  - `test_localize_keeps_pages`: párrafos con páginas `[3, 3, 4]` conservan `[3, 3, 4]` y cada `Sentence.page` es la de su párrafo.
  - `test_localize_single_call`: `len(translator.calls) == 1` y la última entrada de la llamada es el título.
  - `test_localize_empty_chapter`: un capítulo sin párrafos da `paragraphs == []`, `sentences == []`, `translated is True` y no lanza.
  - `test_localize_drops_empty_translations_keeps_pages`: con `fn` que devuelve `""` para el segundo de tres párrafos (páginas `[1, 2, 3]`), quedan 2 párrafos con páginas `[1, 3]`.
  - `test_localize_does_not_mutate_input`: el original sigue con `translated is False` y su texto.
- [ ] **Paso 2:** Ejecutar `tests/test_localize.py`. Esperado: FAIL.
- [ ] **Paso 3:** Implementar.
- [ ] **Paso 4:** Ejecutar la suite completa. Esperado: PASS.
- [ ] **Paso 5:** Commit `"Reconstruir el capítulo traducido conservando páginas y navegación"`.

### Task 5: Migraciones, marca por obra, modo del progreso y `SourceKind.TEXT`

**Archivos:**
- Modificar: `lector/models.py`, `lector/persistence/database.py`, `lector/persistence/repositories.py`, `lector/services/progress_writer.py`, `lector/ui/history_dialog.py` (`KIND_TEXT`).
- Pruebas: `tests/test_migrations.py`; añadir casos a `tests/test_progress.py`.

**Interfaces:**
- **Consume:** nada nuevo.
- **Produce:**
  - `SourceKind.TEXT = "text"`. `KIND_TEXT[SourceKind.TEXT] = "Texto"` en el historial.
  - En `database.py`: `SCHEMA` no cambia (es la versión 0). `MIGRATIONS: list[str]`, donde el paso 1 es `ALTER TABLE documents ADD COLUMN translate INTEGER NULL; ALTER TABLE progress ADD COLUMN translated INTEGER NOT NULL DEFAULT 0`. `SCHEMA_VERSION = len(MIGRATIONS)`. `migrate(conn) -> None` lee `PRAGMA user_version` y aplica en orden, cada paso con su `PRAGMA user_version = n` en la misma transacción. Una base con una versión mayor que `SCHEMA_VERSION` se abre sin tocarla (con aviso en el registro). `_connect` llama `migrate` tras `executescript(SCHEMA)` y antes de `quick_check`.
  - `DocumentRepo.get_translate(doc_id: str) -> bool | None` y `DocumentRepo.set_translate(doc_id: str, value: bool | None) -> None`. Valores en la columna: `NULL` = sin decidir, `1` = sí, `0` = no. `upsert` **no** toca `translate` (reabrir una obra conserva la marca).
  - `ProgressRecord.translated: bool = False` (último campo); `ProgressRepo.save/get/latest` y `list_recent` lo guardan y lo leen.
  - `make_record(..., translated: bool = False)`.
  - `ChapterRepo.purge_all_text()` no toca los capítulos de documentos con `kind = 'text'`.

- [ ] **Paso 1:** Escribir las pruebas que deben fallar:
  - `test_migrates_v0_database_keeping_progress`: crea con `sqlite3` una base con `database.SCHEMA` (versión 0), inserta un documento y un progreso en la frase 7, y la abre con `open_database`. Comprueba `PRAGMA user_version == SCHEMA_VERSION == 1`, que el progreso sigue en la frase 7, `translated is False` y `get_translate(doc) is None`.
  - `test_migration_is_idempotent`: abrir dos veces no falla y la versión sigue en 1.
  - `test_fresh_database_has_new_columns`.
  - `test_newer_database_untouched`: con `user_version = 99`, abre sin error y la versión sigue en 99.
  - `test_translate_flag_roundtrip`: `None` → `True` → `False` → `None`; un `upsert` posterior del mismo documento conserva `True`.
  - `test_progress_translated_roundtrip` (en `test_progress.py`): guardar con `translated=True` y leerlo con `get`, `latest` y `list_recent`.
  - `test_purge_keeps_pasted_text`: un documento `TEXT` y otro `URL` con texto guardado; tras `purge_all_text()`, `get_text` del `TEXT` no es `None` y el del `URL` sí lo es.
- [ ] **Paso 2:** Ejecutar `tests/test_migrations.py tests/test_progress.py`. Esperado: FAIL.
- [ ] **Paso 3:** Implementar.
- [ ] **Paso 4:** Ejecutar la suite completa. Esperado: PASS.
- [ ] **Paso 5:** Commit `"Añadir migraciones y la marca de traducción por obra"`.

### Task 6: Traducción en el navegador de capítulos

**Archivos:**
- Modificar: `lector/services/navigator.py`.
- Pruebas: `tests/test_navigator_translation.py` (reutiliza los ayudantes de `tests/test_navigator.py`).

**Interfaces:**
- **Consume:** `Chapter.translated`, `localize` (Task 4), `TranslationFailed` (Task 2), `SourceKind.TEXT` (Task 5).
- **Produce** en `navigator.py`:
  - `Localize = Callable[[Chapter], Awaitable[Chapter]]`.
  - `ChapterNavigator.__init__(..., localize: Localize | None = None)` (palabra clave, al final). Propiedad `translates: bool` = `localize is not None`.
  - `on_translating: Callable[[bool], None]` (por defecto no hace nada): `True`/`False` alrededor de cada carga **en primer plano** que no está en caché y va a traducir (`get`, `next_of`, `prev_of`, `adopt`). La precarga nunca avisa.
  - `async _admit(self, original: Chapter, requested: str, foreground: bool) -> Chapter`: el **único** punto que llama a `localize` (si `translates`) y después a `_remember` con el resultado. `_load_once` (texto guardado y fuente) y `_reload` pasan por él. `_persist` sigue recibiendo el original y va **antes** de `_admit`.
  - `_load_once(ref, foreground: bool)`: la precarga pasa `False`.
  - `async adopt(self, chapter: Chapter) -> Chapter`: entrega un capítulo que llega de fuera del navegador (la vista previa o `session.first`) en el modo del navegador, con el candado por *locator* de `_load_once`:
    - Modo traducir y `chapter.translated`: lo recuerda y lo devuelve.
    - Modo traducir y sin traducir: si está en caché, la copia de la caché; si no, `_admit`.
    - Sin traducir y sin `translated`: lo devuelve tal cual.
    - Sin traducir y `chapter.translated`: `await self.get(chapter.ref)` (el original).
  - `ready(self, chapter: Chapter) -> bool`: `chapter.translated == self.translates`.
  - `async run_waiting(self, attempt: Callable[[], Awaitable[T]]) -> T`: `_with_wait` en primer plano (avisa `on_waiting`) para trabajo ajeno a los capítulos; lo usa la descarga del modelo (Task 8).
  - `_persist`: guarda el texto si `self._store_text` **o** si el documento es `SourceKind.TEXT`.
- `_with_wait` no cambia: `TranslationFailed` no es recuperable y sale sin esperas.

- [ ] **Paso 1:** Escribir las pruebas que deben fallar (`FakeSource`, `FakeTranslator`, `localize=lambda ch: localize(ch, translator)`):
  - `test_get_returns_translated_and_caches`: `get(ref(1))` da texto en mayúsculas y `translated is True`; un segundo `get` no llama al traductor (`len(calls) == 1`).
  - `test_persists_original`: `repo.get_text("doc1", ref(1).locator).text` es el original.
  - `test_stored_text_translated_offline`: con el capítulo ya guardado y la fuente con `Outage(PageUnreachable())`, `get` devuelve la traducción del texto guardado y `source.loads == []`.
  - `test_prefetch_translates_ahead`: `start_prefetch(cap1)` con `prefetch_ahead=2`; tras terminar, el traductor recibió los textos de 2 y 3, y `next_of(cap1)` devuelve el 2 traducido sin llamada nueva.
  - `test_reload_at_end_is_translated`: documento `URL`; el capítulo 1 guardado sin `next_ref` y la fuente lo devuelve con `next_ref = ref(2)`; `next_of(cap1)` da el 2 traducido, y `get(ref(1))` después da el 1 traducido (la recarga no dejó el original en la caché).
  - `test_prev_of_translated`.
  - `test_adopt_modes`: los cuatro casos de `adopt`; el cuarto devuelve el original desde el texto guardado.
  - `test_adopt_and_prefetch_translate_once`: `adopt(cap2_original)` en paralelo con una precarga que también carga el 2 → el traductor recibe el 2 una sola vez.
  - `test_translation_failure_not_retried`: con `FakeTranslator(failures=[TranslationFailed()])`, `get` lanza `TranslationFailed`, el `FakeClock` no durmió y `on_waiting` nunca recibió `True`.
  - `test_on_translating_foreground_only`: un `get` sin caché emite `[True, False]`; la precarga no emite nada; un `get` en caché no emite nada.
  - `test_run_waiting_retries_recoverable`: un intento que falla dos veces con `PageUnreachable` y luego devuelve 7 → resultado 7 y `on_waiting` emite `[True, False]`; un `TranslationFailed` sale al primer intento.
  - `test_text_document_always_stores_text`: documento `TEXT` con `store_text=False` → el texto queda guardado.
  - `test_no_localize_unchanged`: sin `localize`, `get` devuelve el original con `translated is False`.
- [ ] **Paso 2:** Ejecutar `tests/test_navigator_translation.py`. Esperado: FAIL.
- [ ] **Paso 3:** Implementar.
- [ ] **Paso 4:** Ejecutar la suite completa (incluidas `test_navigator.py` y `test_network_recovery.py`). Esperado: PASS.
- [ ] **Paso 5:** Commit `"Traducir los capítulos en el navegador antes de la caché"`.

### Task 7: Modo de traducción en el controlador (marca ya decidida)

**Archivos:**
- Modificar: `lector/services/reading_controller.py`, `tests/controller_rig.py`.
- Pruebas: `tests/test_controller_translation.py`.

**Interfaces:**
- **Consume:** `ChapterNavigator(localize=)`, `adopt`, `ready` (Task 6); `localize` (Task 4); `DocumentRepo.get_translate`, `ProgressRecord.translated`, `make_record(translated=)` (Task 5); `Translator` (Task 2).
- **Produce** en `reading_controller.py`:
  - `class TranslationModels(Protocol)`: `def is_installed(self) -> bool` y `async def download(self, progress: Callable[[float], None] | None = None) -> None`.
  - `ControllerDeps.translator: Translator | None = None` y `ControllerDeps.translation_models: TranslationModels | None = None`. Sin `translator`, la traducción está apagada: nunca se detecta ni se traduce y todo funciona como hoy.
  - `NavigatorFactory = Callable[[ContentSource, Document, Localize | None], ChapterNavigator]`.
  - `_Session.translate: bool | None`, leída en `_session_for` con `get_translate` (o `False` sin `translator`).
  - `_make_navigator(source, doc, translate: bool)`: pasa `localize=lambda ch: localize(ch, translator)` cuando `translate` es verdadero.
  - `_produce`: un objetivo `Chapter` pasa por `nav.adopt(target)` y un `ChapterRef` por `nav.get`. La referencia a `nav` se vuelve a leer de `self._session.nav` después (Task 8 puede rehacerlo).
  - `_target_for` y `_first_target` solo devuelven `session.first` si `session.nav.ready(session.first)`; si no, su `ref`.
  - `open()`: guarda el **original** (`store_opened`). Si hay `translator`, la marca guardada es `True` y el modelo está instalado, devuelve y guarda en `_preview` el capítulo traducido; si la traducción falla, registra el fallo y devuelve el original. Con la marca sin decidir o `False`, el original.
  - `locate_page`: calcula la frase sobre el capítulo en el modo en que se leerá (`session.nav.adopt` si es la sesión; si es la vista previa, el capítulo tal cual si ya está traducido, `localize` directo si la marca es `True` y el modelo está instalado, y si no el original).
  - `_build_record` pasa `translated=bool(session.translate)`.
  - `_Launch.saved_translated: bool | None = None`: `play()` lo rellena con `progress.translated` al continuar desde el progreso. En `_produce`, si no es `None` y difiere de `bool(session.translate)` cuando el capítulo está listo, empieza en la frase 0 (marca con `_set_mark_before(chapter, 0)` y guardado forzado).
- **Produce** en `tests/controller_rig.py`: `ControllerRig(..., translator=None, translation_models=None)`; la fábrica de navegador acepta `localize` y lo pasa. Ayudante `async def start_translated(rig, locator, flag: bool | None = True) -> Document`: abre, fija la marca con `set_translate` y hace `play`.

- [ ] **Paso 1:** Escribir las pruebas que deben fallar (`story_rig` + `FakeTranslator` + `FakeTranslationModels(installed=True)`):
  - `test_reads_translated_when_flag_on`: cada frase oída (`events.sentences[i][1]`) está en mayúsculas; el último `on_document` trae `chapter.translated is True`.
  - `test_continuous_next_chapter_translated`: al oír el capítulo 1 entero, las frases del 2 también llegan en mayúsculas.
  - `test_go_to_chapter_translated`: `go_to_chapter(STORY_ID, story_ref(3).locator)` → el 3 suena traducido.
  - `test_preview_translated_when_flag_known`: segunda apertura con marca `True` → `open()` devuelve `translated is True` y `repos.chapters.get_text(...).text` es el original.
  - `test_preview_original_when_flag_undecided`: marca `None` → `open()` devuelve el original y el traductor no se llamó.
  - `test_flag_off_reads_original`: marca `False` → frases originales y el traductor no se llamó.
  - `test_no_translator_ignores_flag`: rig sin `translator` y marca `True` → original.
  - `test_progress_records_mode`: el progreso guardado tiene `translated is True`.
  - `test_resume_restarts_chapter_when_mode_differs`: progreso guardado con `translated=False` en la frase 5 del capítulo 2 y marca `True` → al hacer `play(STORY_ID)`, la primera frase oída es `("Cap 2", 0)`.
  - `test_resume_keeps_position_when_mode_matches`: el mismo caso con `translated=True` → la primera frase oída es la 6.
  - `test_locate_page_uses_translated_sentences`: documento `PDF` en memoria (locators `"pages:1-2"`), marca `True` y `FakeTranslator(fn=lambda p: p + " Extra.")` (una frase más por párrafo). La `Position` de la página 2 tiene el `sentence_index` del capítulo traducido, no del original.
- [ ] **Paso 2:** Ejecutar `tests/test_controller_translation.py`. Esperado: FAIL.
- [ ] **Paso 3:** Implementar en el controlador y en el rig.
- [ ] **Paso 4:** Ejecutar la suite completa. Esperado: PASS (las pruebas existentes no pasan `translator`).
- [ ] **Paso 5:** Commit `"Leer traducidas las obras marcadas para traducir"`.

### Task 8: Detección de idioma, descarga automática y actividad visible

**Archivos:**
- Modificar: `lector/services/reading_controller.py`, `lector/services/worker.py`, `tests/controller_rig.py` (`EventLog`).
- Pruebas: añadir a `tests/test_controller_translation.py`.

**Interfaces:**
- **Consume:** `detect_language` (Task 1), `DocumentRepo.set_translate` (Task 5), `run_waiting`, `on_translating` (Task 6), `TranslationModels` (Task 7).
- **Produce:**
  - `ControllerEvents.on_activity(self, text: str) -> None`: `""` = sin actividad. Constantes `TRANSLATING` y `TRANSLATOR_DOWNLOADING` (ver Restricciones globales). El porcentaje se emite solo cuando cambia su valor entero.
  - `QtEventBridge.activity_sig = Signal(str)` y `on_activity`; `EventLog.activities: list[str]` y `on_activity`.
  - `_decide(self, chapter: Chapter) -> Chapter` (en el productor): solo actúa si `session.translate is None` y hay `translator`. Ejecuta `detect_language(chapter.text)`:
    - `"en"`: guarda `True`, rehace el navegador en modo traducir (`_rebuild_navigator(True)`) y devuelve el capítulo traducido (`_ensure_translator` + `nav.adopt`).
    - `"es"`: guarda `False` (la sesión sigue en modo original).
    - `None`: no guarda nada ni traduce.

    Se llama con el primer capítulo y con **cada** capítulo siguiente mientras la marca siga sin decidir.
  - `_rebuild_navigator(self, translate: bool) -> None` (async): cierra el navegador actual, crea otro con `_make_navigator`, conecta `on_waiting` y `on_translating`, y actualiza `session.nav` y `session.translate`.
  - `_ensure_translator(self) -> None` (async): si `translation_models.is_installed()`, vuelve. Si no, `_loading = True`, emite `TRANSLATOR_DOWNLOADING` con el porcentaje y llama `await session.nav.run_waiting(lambda: models.download(report))`: un error recuperable → WAITING_NETWORK y reintento; uno no recuperable sale al productor. Al terminar emite `""`. Se llama al empezar **cada** `_produce` (también los relanzados por «Reanudar») cuando la sesión está en modo traducir, y en `_decide` al pasar a ese modo.
  - Actividad `TRANSLATING` mientras el navegador avise `on_translating(True)` (contador) y no haya descarga en curso. Mientras traduce el primer capítulo, `_loading = True` (estado LOADING).
  - `_Launch.page: int | None = None`, que `play()` rellena con `start.page`. Si `_decide` cambia el modo del capítulo de arranque, la frase de inicio pasa a ser la primera con `page >= launch.page` del capítulo traducido (o la 0 sin página).

- [ ] **Paso 1:** Escribir las pruebas que deben fallar:
  - `test_detects_english_from_history_without_preview`: primer rig: abre, se detiene y se cierra. Un segundo rig sobre la misma base hace `play(STORY_ID)` sin `open()`, con capítulos en inglés (`texts=` de frases inglesas de ≥ 8 palabras frecuentes). Resultado: `get_translate(STORY_ID) is True` y las frases suenan en mayúsculas.
  - `test_detects_spanish_saves_no`: historia española → marca `False` y `translator.calls == []`.
  - `test_separator_only_first_chapter_decides_on_next`: capítulo 1 = `["***", "* * *"]` y capítulo 2 en inglés. Tras el 1, la marca sigue `None`; el 2 suena en mayúsculas y la marca pasa a `True`. Ninguna frase inglesa llega a sonar.
  - `test_empty_first_chapter_does_not_decide`: un capítulo 1 sin texto deja la marca en `None` y la lectura sigue con el 2.
  - `test_auto_downloads_model_then_reads`: `FakeTranslationModels(installed=False, gate=...)`. Durante la espera, el estado es `LOADING` y `"Descargando el traductor… 50 %"` está en `events.activities`. Al abrir `gate`, `downloads == 1`, suenan frases en mayúsculas y la última actividad es `""`.
  - `test_download_offline_waits_then_resumes`: `failures=[PageUnreachable(), PageUnreachable()]` → `WAITING_NETWORK` aparece en `events.states`, `downloads == 3` y después se lee traducido; ninguna frase oída tiene minúsculas.
  - `test_download_cut_at_99_retries_and_reads`: un `FakeTranslationModels` cuya primera descarga informa `0.99` y lanza `PageUnreachable` → se reintenta, se lee traducido y el estado pasa por `WAITING_NETWORK`.
  - `test_stop_during_download_cancels`: con la descarga bloqueada en `gate`, `stop()` deja el estado `STOPPED`, `rig.producers() == 0` y ninguna frase oída.
  - `test_translating_activity_on_first_chapter`: con `FakeTranslator(gate=...)`, el estado es `LOADING` y `events.activities[-1] == "Traduciendo…"`; al abrir `gate`, la actividad vuelve a `""` y el estado pasa a `READING`.
  - `test_leer_returns_immediately`: con la descarga bloqueada, `rig.play()` vuelve antes del tope de `WAIT_S` (no espera a la descarga).
- [ ] **Paso 2:** Ejecutar las pruebas nuevas. Esperado: FAIL.
- [ ] **Paso 3:** Implementar.
- [ ] **Paso 4:** Ejecutar la suite completa. Esperado: PASS.
- [ ] **Paso 5:** Commit `"Detectar obras en inglés y descargar el traductor sin esperar al usuario"`.

### Task 9: Fallo de traducción → pausa con aviso

**Archivos:**
- Modificar: `lector/services/reading_controller.py`.
- Pruebas: añadir a `tests/test_controller_translation.py`.

**Interfaces:**
- **Consume:** `TranslationFailed`, `TRANSLATOR_MISSING`, `TRANSLATOR_DOWNLOAD_BROKEN` (Task 2); `_ensure_translator` (Task 8).
- **Produce:**
  - En `_produce`, la rama de `EdgeVoiceUnavailable` se amplía a `isinstance(exc, (EdgeVoiceUnavailable, TranslationFailed))`: `_request_save(force=True)` y `_finish(_End(SessionState.PAUSED, ("warn", exc.user_message), hold=True))`.
  - `_relaunch_held`: si el objetivo pendiente es un `Chapter` **y ya se mostró** (`_shown_locator is not None`), relanza desde él como hoy; si no (falló el primer capítulo), relanza `_last_launch` (con `show=True`). El relanzamiento vuelve a pasar por `_ensure_translator`, así que «Reanudar» descarga el modelo si falta.
  - Los saltos manuales (`next_chapter`, `prev_chapter`, `go_to_chapter`, `choose_next`) ya muestran el aviso de un `LectorError` y se quedan en el capítulo actual: no cambian.

- [ ] **Paso 1:** Escribir las pruebas que deben fallar:
  - `test_translation_failure_pauses_with_notice`: `FakeTranslator(failures=[TranslationFailed()])` en el primer capítulo. Resultado: estado `PAUSED`, `("warn", TranslationFailed.user_message)` en `events.notices`, `WAITING_NETWORK` no está en `events.states`, `len(translator.calls) == 1` y ninguna frase oída.
  - `test_resume_retries_translation`: tras el caso anterior, `resume()` → suena la frase 0 del capítulo 1 traducida y llega `on_document` del capítulo 1.
  - `test_failure_on_next_chapter_holds_after_queue`: un `fn` lanza `TranslationFailed()` para los textos del capítulo 2 mientras `broken["on"]` sea verdadero (falla la precarga y el primer plano). El capítulo 1 se oye entero; luego, `PAUSED` con aviso. Tras `resume()`, la siguiente frase oída es `("CAP 2", 0)` y no se repite ninguna del 1.
  - `test_model_deleted_mid_session`: leyendo el capítulo 1 traducido, se pone `models.installed = False` y un `fn` lanza `TranslationFailed(TRANSLATOR_MISSING)` en toda llamada mientras `broken["on"]`. Resultado: pausa con `TRANSLATOR_MISSING`. Después `broken["on"] = False` y `resume()`: `models.downloads == 1` y el 2 suena en mayúsculas. En ningún momento se oye una frase con minúsculas.
  - `test_broken_download_holds`: `FakeTranslationModels(installed=False, failures=[TranslationFailed(TRANSLATOR_DOWNLOAD_BROKEN)])` → `PAUSED` con ese aviso y sin `WAITING_NETWORK`; `resume()` descarga de nuevo y lee.
  - `test_manual_jump_translation_failure_stays`: `next_chapter()` con el 2 fallando → aviso `warn`, se sigue oyendo el capítulo 1 y la sesión no se pausa.
- [ ] **Paso 2:** Ejecutar las pruebas nuevas. Esperado: FAIL.
- [ ] **Paso 3:** Implementar.
- [ ] **Paso 4:** Ejecutar la suite completa (incluidas las de `EdgeVoiceUnavailable` en `test_engine_fallback.py` y `test_reading_controller.py`). Esperado: PASS.
- [ ] **Paso 5:** Commit `"Un fallo de traducción deja la lectura en pausa con aviso"`.

### Task 10: Cambiar la marca a mitad de lectura

**Archivos:**
- Modificar: `lector/services/reading_controller.py`.
- Pruebas: añadir a `tests/test_controller_translation.py`.

**Interfaces:**
- **Consume:** `_rebuild_navigator` (Task 8), `DocumentRepo.set_translate` (Task 5).
- **Produce:** `async ReadingController.set_translate(self, doc_id: str, on: bool) -> None`, bajo `self._lock`:
  - Guarda la marca.
  - Si hay sesión de `doc_id` y está activa: como `_restart_locked` (`_epoch += 1`, `_cancel_producer()`, `player.clear()`, `_planned.clear()`), luego `_rebuild_navigator(on)`, `_shown_locator = None` y lanza `_Launch(capítulo_actual.ref, 0, True, True)`: el capítulo actual desde la frase 0, recargado en el modo nuevo. Una pausa se respeta.
  - Si hay sesión de `doc_id` pero no está activa, solo `_rebuild_navigator(on)`.
  - Sin sesión de ese documento, solo guarda.
  - Sin `translator`, no hace nada.

- [ ] **Paso 1:** Escribir las pruebas que deben fallar:
  - `test_toggle_off_restarts_chapter_in_original`: leyendo la frase 3 del capítulo 1 traducido, `set_translate(STORY_ID, False)` → la siguiente frase oída es `("Cap 1", 0)` con el texto original; `get_translate(...) is False`; el último `on_document` trae `translated is False`.
  - `test_toggle_on_restarts_chapter_translated`: el caso inverso.
  - `test_toggle_while_prefetch_translating`: con el capítulo 1 ya sonando traducido, se pone `translator.gate = asyncio.Event()` y se lanza la precarga del 2, que queda bloqueada traduciendo. Se apaga la marca y luego se abre `gate`. Resultado: el capítulo 1 vuelve a sonar desde la 0 en original; al terminar, el 2 suena en original; `translator.max_active == 1`; y ninguna frase en mayúsculas se oye después del cambio.
  - `test_toggle_while_paused_stays_paused`: en pausa → tras el cambio el estado sigue `PAUSED` y, al reanudar, suena la frase 0.
  - `test_toggle_without_session_only_saves`: sin sesión, solo cambia la marca y no hay productor.
  - `test_toggle_saves_mode_in_progress`: tras apagar, el progreso guardado tiene `translated is False` y `sentence_index == -1` en el capítulo 1.
- [ ] **Paso 2:** Ejecutar las pruebas nuevas. Esperado: FAIL.
- [ ] **Paso 3:** Implementar.
- [ ] **Paso 4:** Ejecutar la suite completa. Esperado: PASS.
- [ ] **Paso 5:** Commit `"Cambiar la traducción de una obra rehace el navegador y reinicia el capítulo"`.

### Task 11: Leer texto pegado

**Archivos:**
- Crear: `lector/content/pasted_text.py`.
- Modificar: `lector/services/reading_controller.py`.
- Pruebas: `tests/test_pasted_text.py`.

**Interfaces:**
- **Consume:** `strip_format_chars` (Task 1), `SourceKind.TEXT` y la purga (Task 5), el guardado de texto `TEXT` en el navegador (Task 6), `_decide` (Task 8).
- **Produce** en `lector/content/pasted_text.py`:
  - `TEXT_LOCATOR_PREFIX = "text:"`, `PASTED_TITLE_MAX = 80`.
  - `make_pasted_document(text: str) -> tuple[Document, Chapter]`:
    - Limpia con `strip_format_chars` y normaliza los saltos de línea.
    - Cada línea no vacía es un párrafo (página `None`). Sin párrafos → `NoExtractableText`.
    - `doc_id` = los primeros 16 caracteres hexadecimales de SHA-256 del texto limpio. Locator y `origin` = `f"text:{doc_id}"`.
    - Título = primera línea, recortada a `PASTED_TITLE_MAX` caracteres con `"…"` si se corta.
    - `Document(kind=SourceKind.TEXT, canonical_url=None, work_prefix=None, file_hash=None, chapters=[ref])` con `ChapterRef(0, título, locator)`; capítulo sin `next_ref` ni `prev_ref`.
  - `class PastedTextSource` (cumple `ContentSource`): `__init__(self, document: Document, chapters: ChapterRepo, chapter: Chapter | None = None)`. `load_chapter(ref)` devuelve el capítulo en memoria o el guardado (`get_text` en un hilo). Si no está guardado, `NoExtractableText`. `list_chapters()` devuelve `document.chapters`; `open` lanza `NotImplementedError`.
- **Produce** en el controlador:
  - `async open_text(self, text: str) -> tuple[Document, Chapter, ProgressRecord | None]`: como `open()`, pero con `make_pasted_document` y `store_opened(..., store_text=True)` siempre. Vista previa con `PastedTextSource`.
  - `_session_for`: rama `SourceKind.TEXT` → `PastedTextSource(doc, self._repos.chapters)`, sin `check_file` ni `_open_source`.
  - Al terminar un documento `TEXT` en lectura continua: `_End(SessionState.COMPLETED, ("info", CHAPTER_FINISHED))`, no `NO_MORE_CHAPTERS`.

- [ ] **Paso 1:** Escribir las pruebas que deben fallar:
  - `test_pasted_document_identity`: el mismo texto da el mismo `doc_id` (16 hexadecimales). El título de una primera línea de 100 caracteres mide 81 y termina en `"…"`.
  - `test_pasted_text_strips_invisible`: `"Hola​ mundo﻿"` da el párrafo `"Hola mundo"`.
  - `test_paragraph_per_line`: `"Uno.\n\nDos.\nTres."` da 3 párrafos.
  - `test_empty_paste_raises`: `"  \n​\n"` lanza `NoExtractableText`.
  - `test_open_text_stores_even_with_store_text_off`: con `store_text=False`, `open_text` y lectura → `get_text` no es `None`.
  - `test_pasted_text_survives_privacy_purge`: tras `purge_all_text()`, un rig nuevo sobre la misma base hace `play(doc_id)` y se oye el texto; `source_opener` no se llamó.
  - `test_pasted_english_is_translated`: un texto inglés pegado suena en mayúsculas y la marca queda `True`.
  - `test_pasted_text_ends_with_chapter_finished`: al terminar, estado `COMPLETED` y aviso `("info", "Terminó el capítulo.")`.
- [ ] **Paso 2:** Ejecutar `tests/test_pasted_text.py`. Esperado: FAIL.
- [ ] **Paso 3:** Implementar.
- [ ] **Paso 4:** Ejecutar la suite completa. Esperado: PASS.
- [ ] **Paso 5:** Commit `"Leer texto pegado como un documento de un capítulo"`.

### Task 12: Ventana — insignia, interruptor, actividad y «Pegar texto…»

**Archivos:**
- Modificar: `lector/ui/main_window.py`, `lector/ui/open_flow.py`.
- Crear: `lector/ui/paste_dialog.py`.
- Pruebas: `tests/test_translation_ui.py` (con el doble `ctl` y los *fixtures* de `tests/test_ui.py`; al doble se le añaden `open_text` y `set_translate`).

**Interfaces:**
- **Consume:** `activity_sig` (Task 8), `Chapter.translated` (Task 4), `ReadingController.set_translate` (Task 10), `ReadingController.open_text` (Task 11).
- **Produce:**
  - `MainWindow.__init__(..., translation: TranslationTools | None = None)` (palabra clave; `TranslationTools` de Task 3). Aquí solo importa si es `None`.
  - Widgets:
    - `translated_label = QLabel(TRANSLATED_BADGE)` junto al título: visible solo si el capítulo de `on_document` tiene `translated`.
    - `translate_check = QCheckBox(TRANSLATE_TOGGLE)`: visible si `translation is not None` y hay documento. Marcado según `chapter.translated`, con las señales bloqueadas al actualizarlo. Su `clicked(on)` → `self._run(self._ctl.set_translate(doc_id, on))`.
    - `activity_label` en la barra de estado: muestra el texto de `activity_sig` y se oculta con `""`.
    - `paste_button = QPushButton("Pegar texto…")` junto a «Abrir PDF/EPUB…»; se desactiva junto a los otros durante `_set_opening`.
  - `PasteTextDialog(QDialog)` en `paste_dialog.py`: título `"Pegar texto"`, `text_edit: QPlainTextEdit`, botones `"Leer"` y `"Cancelar"` (`"Leer"` desactivado con el texto vacío) y `text() -> str`.
  - `OpenFlowMixin._on_paste_clicked()`: abre el diálogo (dentro de `own_native_dialog()`); al aceptarlo, `_start_open("Texto pegado", self._ctl.open_text(text), autoplay=True, confirmed=True)`.

- [ ] **Paso 1:** Escribir las pruebas que deben fallar:
  - `test_badge_and_toggle_follow_chapter`: emitir `document_sig` con un capítulo `translated=True` → `translated_label.isVisible()` y `translate_check.isChecked()`; con `translated=False`, la insignia se oculta y la casilla se desmarca sin llamar a `set_translate`.
  - `test_toggle_calls_set_translate`: un clic → el doble registra `set_translate(doc_id, False)`.
  - `test_toggle_hidden_without_translation`: con `translation=None`, `translate_check` nunca se ve.
  - `test_activity_shown_in_status_bar`: `activity_sig.emit("Descargando el traductor… 42 %")` → `activity_label.text()` es ese texto y se ve; con `""`, se oculta.
  - `test_paste_reads_text`: con `PasteTextDialog.exec` parcheado para aceptar con `"Hello there."`, el doble registra `open_text("Hello there.")` y después `play(doc_id, None)`.
  - `test_paste_cancel_does_nothing`.
  - `test_paste_button_disabled_while_opening`.
- [ ] **Paso 2:** Ejecutar `tests/test_translation_ui.py`. Esperado: FAIL.
- [ ] **Paso 3:** Implementar.
- [ ] **Paso 4:** Ejecutar la suite completa (incluidas `test_ui.py` y `test_settings_ui.py`). Esperado: PASS.
- [ ] **Paso 5:** Commit `"Mostrar la traducción en la ventana y añadir «Pegar texto…»"`.

### Task 13: Pestaña «Traducción» en Configuración

**Archivos:**
- Modificar: `lector/ui/settings_dialog.py`, `lector/ui/main_window.py` (pasa `translation` a `SettingsServices`).
- Crear: `lector/ui/translation_setup.py`.
- Pruebas: añadir a `tests/test_translation_ui.py`.

**Interfaces:**
- **Consume:** `TranslationTools`, `TranslationModelManager` (Task 3), `LocalTranslator.unload` (Task 2).
- **Produce:**
  - `SettingsServices.translation: TranslationTools | None = None`. Con valor, `SettingsDialog` añade la pestaña `"Traducción"` (después de «Lectura»).
  - En `lector/ui/translation_setup.py`:
    - `class TranslatorDownloads(QObject)`: `progress = Signal(float)`, `finished = Signal(bool, str)` y `start() -> bool`. La descarga corre en el trabajador, igual que `PiperDownloads`.
    - `class TranslationPanel(QWidget)`: `__init__(self, worker: AsyncWorker, tools: TranslationTools, downloads: TranslatorDownloads)`.
      - `status_label` con tres estados: `"Instalado ({mb} MB en disco)."`, `"No instalado. Se descargará solo (88 MB) cuando una obra en inglés lo necesite."` y `"Descargando… {percent} %"`.
      - `download_button` (`"Descargar ahora"`, oculto si está instalado) y `delete_button` (`"Borrar el traductor"`, visible si está instalado).
      - Borrar pide confirmación (`QMessageBox.question` con `"¿Borrar el traductor? Se volverá a descargar (88 MB) cuando una obra lo necesite."`) y ejecuta en el trabajador `translator.unload()` y luego `manager.delete()` en un hilo.
      - El estado se lee en el trabajador (`is_installed`, `installed_bytes`).

- [ ] **Paso 1:** Escribir las pruebas que deben fallar (`TranslationModelManager` sobre `tmp_path` con un transporte simulado como en Task 3, y un `LocalTranslator` con cargador falso):
  - `test_translation_tab_present_only_with_tools`.
  - `test_status_not_installed_then_download`: muestra el texto de «No instalado»; `download_button` → la descarga ocurre fuera del hilo de la interfaz, el estado pasa por `"Descargando…"` y termina en `"Instalado (… MB en disco)."`.
  - `test_delete_unloads_then_deletes`: con la confirmación parcheada a «Sí», se llama a `unload` antes de borrar y queda `is_installed() is False`; con «No», no cambia nada.
- [ ] **Paso 2:** Ejecutar las pruebas nuevas. Esperado: FAIL.
- [ ] **Paso 3:** Implementar.
- [ ] **Paso 4:** Ejecutar la suite completa. Esperado: PASS.
- [ ] **Paso 5:** Commit `"Añadir la pestaña de traducción en la configuración"`.

### Task 14: Bandeja y montaje de la app

**Archivos:**
- Modificar: `lector/ui/tray.py`, `lector/services/app_builder.py`, `lector/ui/app.py`.
- Pruebas: añadir a `tests/test_tray.py` y `tests/test_app_builder.py`.

**Interfaces:**
- **Consume:** todo lo anterior.
- **Produce:**
  - Bandeja:
    - `TrayController` escucha `activity_sig`: el texto de actividad se añade al *tooltip* (`" · "`).
    - Cuando empieza una actividad que empieza por `"Descargando el traductor"` y el usuario no está delante, un globo `TRANSLATOR_DOWNLOAD_NOTICE = "Descargando el traductor (88 MB). La lectura empezará sola al terminar."` (una vez por descarga).
  - `build_services(..., translation: TranslationTools | None = None)`: pasa `translator=translation.translator` y `translation_models=translation.manager` a `ControllerDeps`.
  - `build_app`: crea `TranslationTools(TranslationModelManager(root_dir / TRANSLATE_MODELS_DIRNAME), LocalTranslator(manager.model_dir))` y lo pasa a `build_services` y a `MainWindow(translation=...)`. No importa `ctranslate2` al arrancar.

- [ ] **Paso 1:** Escribir las pruebas que deben fallar:
  - `test_tray_tooltip_shows_activity`: `activity_sig.emit("Traduciendo…")` → el *tooltip* contiene `"Traduciendo…"`; con `""` desaparece.
  - `test_tray_balloon_when_download_starts_unattended`: con el usuario fuera, dos avisos de descarga (`"… 10 %"` y `"… 11 %"`) dan un solo globo con `TRANSLATOR_DOWNLOAD_NOTICE`.
  - `test_build_services_wires_translation` (en `test_app_builder.py`): el `ControllerDeps` del controlador tiene ese traductor y ese gestor.
  - `test_app_starts_without_ctranslate2_loaded`: tras `build_app` en las pruebas existentes, `"ctranslate2" not in sys.modules` (o la prueba se salta si otra ya lo importó en el mismo proceso: se comprueba en un subproceso con `-c`).
- [ ] **Paso 2:** Ejecutar las pruebas nuevas. Esperado: FAIL.
- [ ] **Paso 3:** Implementar.
- [ ] **Paso 4:** Ejecutar la suite completa. Esperado: PASS.
- [ ] **Paso 5:** Prueba manual (macOS). Arrancar `.venv/bin/python main.py`, pulsar «Pegar texto…», pegar dos párrafos en inglés y pulsar «Leer». Esperado:
  - Si falta el modelo, «Descargando el traductor… NN %» en la ventana y en la bandeja; después, «Traduciendo…» y voz española leyendo texto en español.
  - «Traducido del inglés» visible; al desmarcar el interruptor, el capítulo vuelve a empezar en inglés.

  Anotar el resultado en el mensaje de entrega, no en el repo.
- [ ] **Paso 6:** Commit `"Montar la traducción en la app y mostrar la descarga en la bandeja"`.
