# Diseño: leer en español novelas en inglés (traducción local)

Fecha: 2026-11-27. Estado: borrador para aprobación (revisado tras la comprobación de un constructor independiente).

## 1. Intención

El usuario quiere **escuchar en español novelas que solo existen en inglés**, de cualquier fuente que la app ya sabe abrir (webs, EPUB, PDF), con la misma experiencia de siempre: capítulo tras capítulo, sin tocar nada, con la app minimizada mientras juega.

La traducción debe ser **gratuita y en el propio equipo**: sin cuentas, sin claves, sin cupos y sin depender de internet. Es decisión del usuario tras ver las alternativas (Claude, DeepL, Microsoft Translator).

## 2. Objetivos, no objetivos y anti-objetivos

**Objetivos**
- Traducir inglés→español en local cualquier capítulo de web, EPUB o PDF, y leerlo con las voces actuales.
- Que lo que suena (el capítulo actual, sus frases, la frase resaltada) esté en español.
- Continuidad intacta: el capítulo siguiente se traduce mientras suena el actual; la voz nunca espera a la traducción en lectura normal.
- Leer **texto pegado**: el usuario copia un capítulo de cualquier web (por ejemplo noveldex) y la app lo traduce (si está en inglés) y lo lee.

**No objetivos (esta versión)**
- Glosario de nombres y términos (para que «Twin Dragon Swords» salga siempre igual). Se valorará tras usar la v1. *Decisión del asistente, propuesta al usuario sin objeción.*
- Traducir la lista de capítulos del desplegable y el título de la obra: quedan como los da la fuente. Traducir más de 1000 títulos gastaría CPU mientras se juega. *Decisión del asistente.*
- Otros pares de idiomas (solo inglés→español).
- Traducción en la nube (Microsoft/DeepL). Puede añadirse después como motor alternativo.
- Leer noveldex de forma automática.

**Anti-objetivos (aunque funcione, sería un fracaso)**
- Que la traducción baje el rendimiento del juego: nada de GPU y CPU limitada.
- Que la lectura se corte, se quede colgada o espere una respuesta del usuario por la traducción.
- Burlar protecciones de un sitio. noveldex inserta caracteres invisibles y desordena el texto para clientes automáticos y sus condiciones lo prohíben; **no se automatiza**. Entra solo por «pegar texto».
- Que una voz española lea en voz alta texto en inglés sin avisar.

## 3. Restricciones

- Windows (principal) y macOS arm64. Python 3.12. Dependencias con ruedas binarias para ambos.
- Mismo patrón de hilos: el controlador vive en el bucle asyncio del trabajador; el trabajo pesado va a `asyncio.to_thread`.
- La traducción debe funcionar sin red (la lectura offline con texto guardado ya existe).
- Pruebas automáticas sin descargar el modelo real (un traductor falso inyectable, como `FakeEdge`/`FakePiper`).
- Licencias: el modelo Argos en→es (entrenado con OpenSubtitles, ParaCrawl y UNPC vía OPUS) **no declara licencia en su paquete**. Hay que verificarla antes de distribuir; para uso personal no bloquea.

## 4. Enfoques considerados

**Dónde se traduce** (elegido por el usuario: **A**)
- **A. Capítulo entero al cargarlo.** Se obtiene el capítulo original, se traduce completo y se reconstruye el `Chapter` en español; todo lo de después (frases, fragmentos, resaltado, progreso) trabaja sobre el español. El siguiente se traduce en la precarga. *Elegido: lo que se ve coincide con lo que se oye.*
- B. Fragmento a fragmento justo antes de la voz. Más simple, pero la vista previa y la frase resaltada quedarían en inglés. Descartado.

**Qué traduce** (elegido por el usuario: **local**)
- **Modelo Argos/OPUS-MT en→es con CTranslate2 + SentencePiece**, en CPU con 2 hilos. Medido en la prueba: ~300 palabras/s, ~10 s por capítulo de 3000 palabras; 88 MB de descarga, 188 MB en disco. Calidad legible pero literal (falla en verbos figurados, mezcla nombres, a veces pierde comillas).
- Descartados: LLM local (usa GPU, compite con el juego); servicios en la nube (cuenta y cupo; posible ampliación futura); traductores gratuitos no oficiales (se cortan).

**Cuándo se decide traducir una obra en inglés** (elegido por el usuario: **1**)
- **1. Traducir siempre y descargar sola.** Sin preguntar ni esperar; se puede apagar por obra. Si falta el modelo, se descarga una vez mostrando el estado en la bandeja y luego se lee. *Elegido: la lectura nunca espera al usuario.*
- 2. Preguntar si el usuario está delante; si no, como la 1. Descartado: más complejo y poco valor.
- 3. Preguntar siempre. Descartado: si el usuario volvió al juego, la lectura se queda parada.

## 5. Diseño

### 5.1 Motor de traducción — `lector/translate/`
- `Translator` (protocolo): `async translate_paragraphs(paragraphs: list[str]) -> list[str]`, misma longitud y orden. Una entrada vacía devuelve vacía.
- `LocalTranslator`: carga perezosa del modelo (`ctranslate2.Translator(device="cpu", inter_threads=1, intra_threads=2)` + `sentencepiece`), una sola instancia por proceso, trabajo en `asyncio.to_thread` serializado con un candado (no dos traducciones a la vez).
  - Parte cada párrafo en frases, traduce por lotes con `beam_size=2` y une con espacios. No toca frases sin letras (separadores «***»).
  - Limpieza mínima: quitar caracteres de formato invisibles (categoría Unicode `Cf`) de la entrada; equilibrar comillas si el original abría o cerraba una y la traducción la perdió.
  - Cualquier fallo se lanza como `TranslationFailed`, un `LectorError` **no recuperable** (ver 5.5).
- `TranslationModelManager`: mismo enfoque que `PiperModelManager` (`lector/tts/piper_engine.py`): descarga en streaming con httpx a un `.part` y renombrado atómico; **no** usa `SafeFetcher` (tope de 5 MB y cuerpo en memoria). Host permitido propio: `argos-net.com`. URL fija `https://argos-net.com/v1/translate-en_es-1_0.argosmodel`. Tope de tamaño (p. ej. 200 MB), descompresión del zip a una carpeta temporal, comprobación de que trae `model/model.bin` y `sentencepiece.model`, y renombrado a `translate-models/en_es/` en la carpeta de datos (junto a `piper-voices/`). `is_installed()`, `download(progress)`.

### 5.2 Dónde se engancha
- **En el `ChapterNavigator`** (`lector/services/navigator.py`), que es por donde pasan los capítulos de lectura, precarga, siguiente/anterior y desplegable. Hay **tres** caminos que obtienen el original y los tres deben pasar por la traducción antes de llegar a la caché y al controlador: `_load_once` (fuente o texto guardado), `_read_stored`, y `_reload` (recarga de capítulos web al final de cada capítulo, vía `_resolve_next`). Lo más limpio: una función única `localize(chapter) -> Chapter` que el navegador aplica en un solo punto antes de `_remember`.
- `localize` traduce los párrafos y reconstruye el capítulo con `build_chapter_text` (conservando `page` de cada párrafo, `ref`, `next_ref`, `prev_ref`, `next_candidates`). Traduce el título del capítulo.
- **Se guarda el original, no la traducción**: `_persist` recibe el original. Así apagar la traducción funciona, el texto guardado sirve sin red y no se duplica el disco.
- **La caché en memoria del navegador guarda la versión traducida.** El navegador se crea con un modo fijo (traducir sí/no); cambiar el modo **rehace el navegador** (no basta con reiniciar el capítulo), igual que `_session_for` crea uno nuevo.
- **La precarga** (`prefetch_ahead`) ya carga los siguientes capítulos: con esto quedan traducidos por adelantado.
- **Caminos fuera del navegador** que también usan `localize`: el primer capítulo de `ReadingController.open()` (vista previa) y `session.first`, y `locate_page()` (PDF).

### 5.3 Activar la traducción (por obra)
- Una marca por documento, «Leer traducido al español», con tres valores: sin decidir / sí / no.
- **La detección vive en el controlador, en `play()`**, no en la vista previa: así cubre también el historial y la recuperación al arrancar, que no pasan por la vista previa (`open_flow.py`). Si la marca está sin decidir, se detecta el idioma del primer capítulo cargado con una heurística sin dependencias (proporción de palabras frecuentes en inglés frente a español). Inglés → marca «sí»; si no → «no». Se guarda y no se vuelve a preguntar.
- **No hay punto de espera nuevo**: «Leer» sigue empezando a leer en el acto. La ventana muestra «Traducido del inglés» junto al título y un interruptor para apagarlo en esa obra.
- **Si el modelo no está instalado** cuando una obra lo necesita: se descarga solo (88 MB) en segundo plano. Mientras, la sesión está en un estado visible de carga («Descargando el traductor… NN %» en la ventana y la bandeja) y luego empieza a leer. Si la descarga falla (sin red), espera y reintenta como cualquier espera de red y lo muestra como «Esperando conexión». Nunca lee el inglés en su lugar.
- **Cambiar la marca a mitad de lectura** rehace el navegador y reinicia el capítulo actual desde el principio (las posiciones del original y de la traducción no se corresponden frase a frase).
- **El progreso guarda en qué modo se guardó.** Al reanudar, si el modo no coincide con la marca actual, se empieza el capítulo desde el principio.

### 5.4 Base de datos
- Hoy no hay sistema de migraciones (`lector/persistence/database.py` solo hace `CREATE TABLE IF NOT EXISTS`). Se añade uno mínimo: `PRAGMA user_version` y pasos `ALTER TABLE` numerados, ejecutados al abrir, con pruebas que parten de una base de la versión actual.
- Cambios: marca de traducción por documento (en `documents`); modo de la posición guardada (en `progress` y `ProgressRecord`); nuevo `SourceKind.TEXT`.

### 5.5 Leer texto pegado
- Nueva entrada en la ventana: «Pegar texto…» (cuadro de texto multilínea + «Leer»). Crea un documento de un solo capítulo (`SourceKind.TEXT`), `doc_id` = hash del texto, título = primera línea recortada. Pasa por la misma detección de idioma y traducción.
- **El texto pegado se guarda siempre** (es la única copia), sea cual sea la opción «guardar texto», y **no** lo borra la limpieza de privacidad (`purge_all_text`). Borrar la obra del historial borra su texto. *Decisión del asistente.*
- `_session_for` necesita una rama propia para `SourceKind.TEXT` (hoy todo lo que no es URL pasa por `check_file` + `_open_source(doc.origin)`): una fuente que sirve el texto guardado.
- Sin capítulo siguiente: al terminar, «Terminó el capítulo.» como hoy.
- Limpia caracteres invisibles (`Cf`) del texto pegado.

### 5.6 Continuidad y fallos
- Lectura normal: la traducción del siguiente ocurre en la precarga mientras suena el actual; la voz no espera.
- Primer capítulo o salto manual: estado de carga visible («Traduciendo…») unos segundos.
- **Un fallo de traducción no puede tratarse como un error de red**: `_with_wait` del navegador reintenta para siempre los `LectorError` recuperables mostrando «Esperando conexión». Por eso `TranslationFailed` es no recuperable y `_produce` en el controlador tiene **una rama propia** que deja la lectura en pausa con aviso (`_End(..., hold=True)`, el mismo mecanismo que usa hoy `EdgeVoiceUnavailable`). «Reanudar» lo reintenta. Nunca se lee el inglés con voz española.
- Sin red: todo funciona (modelo local); solo la primera descarga del modelo necesita internet.

### 5.7 Configuración e interfaz
- Pestaña «Traducción» en Configuración: estado del modelo (instalado / descargando / descargar / tamaño) y botón para borrarlo.
- La ventana muestra «Traducido del inglés» junto al título y el interruptor por obra. La bandeja muestra el estado de descarga del modelo cuando ocurre.

### 5.8 Rendimiento
- 2 hilos de CPU, sin GPU. En la prueba: ~10 s por capítulo de 3000 palabras en el Mac. Un capítulo muy largo (un PDF de 100 páginas como capítulo) puede tardar minutos: el primero muestra «Traduciendo…»; en lectura continua la precarga lo absorbe.

## 6. Pruebas
- Traductor falso inyectable (p. ej. pasa a mayúsculas) para probar el enganche: vista previa, lectura, precarga, siguiente/anterior, desplegable, **recarga al final del capítulo (`_reload`)**, `locate_page`, texto guardado sin red, cambio de marca a mitad de lectura (navegador rehecho, capítulo reiniciado), fallo de traducción → pausa con aviso y reanudar (sin bucle de «Esperando conexión»).
- Detección en `play()` desde historial y recuperación, no solo desde la vista previa.
- Descarga automática del modelo: progreso, fallo sin red → espera, zip incompleto, tope de tamaño, transporte falso.
- Migraciones: base de la versión actual → nueva versión, sin pérdida de progreso.
- `LocalTranslator` real: pruebas marcadas para ejecutarse solo si el modelo está instalado.
- Heurística de idioma con textos cortos en inglés, español y mixtos.
- Texto pegado: creación, limpieza de invisibles, historial, guardado con «guardar texto» apagado, inmune a la limpieza de privacidad.

## 7. Lo que queda a criterio del constructor
- Umbral exacto de la heurística de idioma.
- Detalles de la limpieza de comillas.
- Si `LocalTranslator` reutiliza `split_sentences` o un divisor propio para inglés.
- Cómo se representa la marca de tres valores en la tabla.

## 8. Pendiente de verificar
- Licencia del modelo Argos en→es antes de cualquier distribución.
- Que `ctranslate2` y `sentencepiece` instalan con ruedas en Windows (Python 3.12) además de macOS arm64.
