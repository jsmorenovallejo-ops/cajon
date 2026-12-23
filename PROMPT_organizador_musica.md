# Prompt — Organizador de música para diggers

> Copia todo lo que hay debajo de la línea y pégalo en Claude Code (o en la IA que uses para programar).
> Rellena `[NOMBRE DE LA APP]` si ya tienes nombre.

---

Quiero que construyas una aplicación de escritorio para **Windows 11** que organice bibliotecas de música enormes y caóticas, del tipo que acumula un digger que descarga mucho de Soulseek: miles de carpetas con nombres raros, etiquetas incompletas, archivos sueltos, colaboraciones, nombres con tildes o en otros alfabetos.

La app tiene que ser **rápida, segura (nunca pierde un archivo) y con una interfaz que parezca software de Apple de 2005–2008**, no una app hecha por IA.

Nombre provisional: **[NOMBRE DE LA APP]**. Idioma de la interfaz: español.

## 1. Stack

- Python 3.12 + PySide6 (Qt 6). Estilos con QSS y `QPainter` propio donde QSS no llegue (sombras interiores, pantalla LCD, barras de progreso animadas).
- `mutagen` (leer etiquetas), `rapidfuzz` (coincidencia difusa), `watchdog` (vigilar carpetas), SQLite en modo WAL (índice e historial), QtMultimedia (escuchar un fragmento).
- `pytest` para los tests. PyInstaller para generar un `.exe` portable.
- Todo el trabajo pesado (indexar, buscar, mover) en hilos de fondo: **la interfaz nunca se congela**.

## 2. Función estrella: Barrido por artista

Flujo en 3 pasos, todo con teclado si quiero:

1. Escribo un artista en el campo de búsqueda (con autocompletado desde mi biblioteca, mostrando cuántos archivos tiene cada nombre) y pulso **Enter**.
2. En menos de un segundo veo:
   - **Variantes encontradas**: todas las formas distintas de ese nombre que hay en mi ordenador, con recuento y casilla para incluir/excluir cada una. Ejemplo buscando "Burial":
     `Burial (198)` · `burial (12)` · `Burial & Four Tet (9)` · `Four Tet feat. Burial (2)` · `Burrial (1)` · `Burial Hex (7)` ← este último **desmarcado** por defecto porque es otro artista.
   - **La lista de archivos y carpetas** que coinciden, cada uno con una puntuación de confianza (0–100) y el motivo en texto claro: "etiqueta de artista exacta", "nombre de la carpeta", "colaboración (feat.)", "parecido 88 % a 'Burrial'".
   - Agrupados en **Seguro** (≥ 90, marcados), **Probable** (70–89, marcados) y **Dudoso** (50–69, sin marcar).
3. Elijo la carpeta destino (o la que ya recordaba para ese artista), reviso y pulso **Mover 214 archivos**. Hecho.

Detalles:

- Si casi todo un álbum (≥ 80 % de las pistas) es del artista, se mueve **la carpeta entera** como unidad, con su `cover.jpg`, `.cue`, `.log`, `.nfo`, `.m3u`, etc. Nada de carátulas huérfanas.
- Opción de conservar la estructura de subcarpetas original o aplicar una plantilla: `{Artista}\{Año} - {Álbum}\{Pista} - {Título}`.
- Opción de incluir o no las colaboraciones y remixes donde el artista solo aparece como invitado o remixer.
- Mover o copiar. Doble clic o Espacio en una fila = escuchar 30 s. Botón "Mostrar en el Explorador".
- Al confirmar, el par **artista → carpeta** se guarda como **regla** reutilizable.

## 3. Motor de coincidencias (lo más importante: que acierte)

Fuentes de evidencia, de más a menos fiable: etiquetas (`artist`, `albumartist`, `composer` opcional) → nombre de la carpeta del álbum y carpetas padre → nombre del archivo.

Normalización:

- `casefold`, quitar tildes para comparar (Björk = Bjork, Beyoncé = Beyonce) sin destruir el nombre original. No transliterar japonés, cirílico, etc.
- Nombres de archivo típicos de Soulseek: `_` y `.` como espacios; quitar números de pista (`01 -`, `A1.`, `1-03`), números de catálogo entre corchetes, etiquetas de release tipo `-WEB-2019-GRUPO`, `(Original Mix)`, `[320]`, `(FLAC)`.
- Separadores de colaboración: `&`, `and`, `y`, `x`, `vs`, `vs.`, `feat.`, `ft.`, `featuring`, `with`, `,` y `/` (ojo: AC/DC es un solo artista).
- "The" inicial opcional (The Prodigy = Prodigy).
- **Nunca** dejar un nombre vacío tras normalizar: si pasa (`!!!`, `Sunn O)))`), usar el original.
- Límites de palabra: "Low" no puede coincidir con "Yellow" ni "Lower"; "Air" no con "Airplane". Nombres de ≤ 4 caracteres exigen coincidencia exacta de palabra.
- Similitud difusa con rapidfuzz (`token_set_ratio` / `WRatio`) con umbral ajustable mediante un deslizador, para erratas tipo "Burrial" o "Aphex Twinn".
- **Alias** que defino yo: `MF DOOM = Viktor Vaughn = King Geedorah = Metal Fingers`, `Mos Def = Yasiin Bey`, `坂本龍一 = Ryuichi Sakamoto`. Al barrer uno, busca todos.

Escribe primero el motor con tests (pytest) que cubran como mínimo estos casos:

| Archivo / ruta | Buscando | Resultado esperado |
|---|---|---|
| `01 - Burial - Archangel.mp3` | Burial | coincide (alto) |
| `Burial_-_Untrue-(HDB013)-WEB-2007-XXX\02-burial-archangel.flac` | Burial | coincide (alto) |
| `burial & four tet - moth.mp3` | Burial | coincide, marcado como colaboración |
| `Burial Hex - Initiation.mp3` | Burial | NO coincide, o "dudoso" |
| `track01.mp3` con tag artist = "Daft Punk" | Daft Punk | coincide (alto) |
| `Coldplay - Yellow.mp3` | Low | NO coincide |
| `!!! - Me and Giuliani.mp3` | !!! | coincide |
| `AC_DC - Thunderstruck.mp3` | AC/DC | coincide |
| `Bjork - Joga.flac` | Björk | coincide |
| `Viktor Vaughn - Raedawn.mp3` | MF DOOM (con alias) | coincide |

## 4. Índice de la biblioteca

- Elijo una o varias carpetas raíz (o discos enteros). Primera indexación en segundo plano con progreso visible; después solo relee lo que ha cambiado (tamaño + fecha de modificación).
- Objetivo con 100.000 archivos: búsqueda desde el índice en < 300 ms, re-escaneo incremental en segundos.
- Formatos: mp3, flac, wav, aiff/aif, m4a/alac, ogg, opus, wma, ape, wv, dsf. Además sigue los archivos "acompañantes" (imágenes, cue, log, nfo, m3u).
- Vista **Sin etiquetas**: archivos sin artista en los tags, para revisarlos.

## 5. Mover sin miedo

- **Nunca borra nada.** La primera vez, modo simulación activado por defecto: muestra lo que haría sin hacerlo.
- Mismo disco → renombrado instantáneo. Disco distinto → copiar, verificar (tamaño + hash) y solo entonces quitar el original.
- Historial en SQLite de cada operación (origen, destino, hash, lote, hora). **Deshacer** (Ctrl+Z) el último lote, y deshacer cualquier lote desde la vista Historial, incluso después de reiniciar la app.
- Conflictos en destino: si es idéntico (mismo hash) → saltar y marcar como duplicado. Si es distinto → diálogo: conservar el de mejor calidad (FLAC > WAV/AIFF > MP3 320 > V0 > resto), renombrar con " (2)" o saltar, con casilla "Aplicar a todos".
- Windows: rutas largas (> 260 caracteres, prefijo `\\?\`), caracteres prohibidos `<>:"/\|?*`, nombres reservados (CON, NUL, COM1…), puntos y espacios finales, Unicode NFC/NFD, archivos bloqueados por otro programa.
- Opción de limpiar las carpetas de origen que queden vacías (o solo con `Thumbs.db`, `desktop.ini`, `.DS_Store`).

## 6. Soulseek

- Le indico mi carpeta de descargas (SoulseekQt, Nicotine+ o slskd) y la de incompletos. **Nunca toca** la carpeta de incompletos, ni archivos modificados en los últimos 60 s o bloqueados (siguen descargándose).
- Vista **Bandeja de entrada**: lo que ha llegado nuevo. Las reglas guardadas (artista → carpeta) se aplican automáticamente al llegar o con un botón "Aplicar reglas", según prefiera.
- Aviso si muevo música fuera de mis carpetas compartidas (cambia lo que comparto) y recordatorio de reescanear los compartidos en el cliente.

## 7. Diseño: Apple 2005–2008, NO estética IA

Referencias: iTunes 7–8, el Finder de Mac OS X 10.4 Tiger / 10.5 Leopard, los botones Aqua y la pantalla LCD de iTunes. Es una aplicación de escritorio densa y precisa, no una web.

Layout:

```
+--------------------------------------------------------------------------+
| [Indexar] [Deshacer]   (  LCD: BURIAL · 214 archivos · 3 variantes  )  (Buscar artista...) |
+--------------------+-----------------------------------------------------+
| BIBLIOTECA         |  Artista [ Burial                ]  [ Barrer ]      |
|   Toda la música   |  Variantes:  [x] Burial (198)  [x] Burial & Four Tet (9) |
|   Sin etiquetas    |              [ ] Burial Hex (7)                     |
| SOULSEEK           |-----------------------------------------------------|
|   Bandeja entrada  |  [x] | Conf. | Archivo | Artista (tag) | Carpeta     |
| REGLAS             |  ... filas con rayas alternas tipo iTunes ...       |
|   Burial -> D:\... |-----------------------------------------------------|
| HISTORIAL          |  Destino [ D:\Musica\Burial ] [Elegir...]           |
|                    |  (o) Mover ( ) Copiar     [Cancelar] [Mover 214]    |
+--------------------+-----------------------------------------------------+
| 182.340 archivos indexados · última indexación hace 2 min                |
+--------------------------------------------------------------------------+
```

Paleta (punto de partida, ajústala a ojo):

- Fondo de ventana `#E8E8E8`. Barra de herramientas unificada: degradado vertical `#EAEAEA` → `#C5C5C5`, línea inferior de 1 px `#8E8E8E`.
- Barra lateral tipo iTunes: fondo `#D9E0E8`; cabeceras de sección en mayúsculas, negrita, 11 px, color `#6F7B88`. Ítem seleccionado: degradado `#6A9BD8` → `#3470C2` con texto blanco.
- Tablas: filas alternas `#FFFFFF` / `#EDF3FE`, fila seleccionada `#3875D7` con texto blanco, cabeceras con degradado `#FBFBFB` → `#DCDCDC` y separadores de 1 px.
- Botón Aqua principal (azul gel), en forma de píldora, texto negro, con corte duro a mitad del degradado para el brillo: `qlineargradient` con paradas `0 #D2E9FF`, `0.49 #9CCBFA`, `0.5 #5DA6F3`, `1 #3D8EE9`, borde `#2B64AA`. Botones secundarios igual pero en gris (`#FFFFFF` → `#E6E6E6` | `#D4D4D4` → `#F0F0F0`).
- **Pantalla LCD** arriba en el centro, como la de iTunes: rectángulo redondeado, degradado verdoso pálido `#EEF2DE` → `#D6DDC2`, borde `#8F9A7A`, sombra interior. Muestra el estado: "INDEXANDO… 12.340 / 98.112", "BURIAL · 214 archivos · 3 variantes", "Movidos 214 archivos · Ctrl+Z para deshacer". La barra de progreso va dentro de la LCD.
- Barras de progreso Aqua azules con rayas diagonales animadas (barber pole).
- Campo de búsqueda en forma de cápsula con lupa dibujada.
- Tema alternativo **Graphite** (acentos `#8D98A7` → `#5E6979`) seleccionable en Preferencias.
- Detalles de época: brillo blanco de 1 px en el borde superior de los controles, sombra interior de 1 px en los campos de texto, fondo pinstripe opcional muy sutil (líneas horizontales de 2 px generadas por código).

Tipografía (palo seco moderna, estilo Eurostile):

- Principal: **Saira** (Google Fonts, licencia OFL), de formas cuadradas y técnicas, muy en la línea de Eurostile. **Saira Semi Condensed** en las tablas para que quepan más columnas.
- Display: **Michroma** (OFL, inspirada en Microgramma, la predecesora de Eurostile) para el nombre de la app, la LCD y las cabeceras de sección, en mayúsculas y con tracking amplio.
- Si tengo Eurostile o Eurostile Next instalada, detectarla y permitir usarla desde Preferencias.
- Empaquetar las fuentes en `assets/fonts` junto a su licencia y cargarlas con `QFontDatabase.addApplicationFont`. Números alineados en las tablas. Tamaños de 11 a 13 px: nada de textos gigantes.

Iconos: pequeños, dibujados como SVG propios con degradado y brillo estilo Aqua (carpeta azul, nota musical, disco, flecha de deshacer). Nada de iconos de librería genéricos.

**Prohibido** (delata a una IA):

- Degradados morados o violetas, glassmorphism, desenfoques, neumorfismo.
- Tarjetas flotantes con sombras grandes y difusas, `border-radius` de 16–24 px en todo.
- Fuentes Inter, Roboto, Poppins, Montserrat, Space Grotesk u Orbitron.
- Emojis en la interfaz. Iconos de línea tipo Lucide, Feather, Heroicons o Material.
- Modo oscuro por defecto, aspecto de "dashboard SaaS", hero centrado, ilustraciones planas, pantallas de bienvenida.
- Textos tipo "✨ ¡Magia!", "Potenciado por IA", "¡Vamos allá! 🚀". Textos cortos, secos y precisos: "Barrer", "Mover 214 archivos", "Deshacer último lote".
- Controles enormes. Densidad de escritorio: filas de 18–20 px, controles de 22 px de alto.

## 8. Atajos

Ctrl+F (ir al buscador), Enter (barrer / confirmar), Espacio (escuchar), Ctrl+Z (deshacer), Ctrl+R (reindexar). Supr solo quita una fila de la lista, nunca borra el archivo.

## 9. Cómo quiero que trabajes

1. Antes de programar, propón la estructura de carpetas y el plan, y pregúntame lo que no esté claro (por ejemplo, mis rutas de música y de Soulseek).
2. Construye por fases y comprueba cada una antes de seguir: (a) motor de coincidencias + tests, (b) índice, (c) ventana y tema visual, (d) barrido por artista, (e) mover + deshacer, (f) Soulseek + reglas, (g) `.exe` con PyInstaller.
3. Prueba siempre sobre una carpeta de prueba generada con archivos falsos con nombres feos tipo Soulseek, nunca sobre mi música real hasta que yo lo diga.
4. Entrega: código, `requirements.txt`, `README.md` en español (instalar, ejecutar, compilar el `.exe`) y capturas de la interfaz.

## Fase 2 (no ahora, pero deja la arquitectura preparada)

- Buscador de duplicados (tags + duración; opcional huella acústica con Chromaprint).
- Detector de falsos 320 / FLAC (transcodes) con espectrograma.
- Editor de etiquetas por lotes y renombrado con plantillas.
- Ordenar por sello, año o género; consulta opcional a Discogs / MusicBrainz.
