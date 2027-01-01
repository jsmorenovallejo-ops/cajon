# Cajón · by corsa

**Organizador de música para diggers y DJs, para Windows.** Pensado para quien descarga mucho de Soulseek y tiene miles de canciones repartidas por todo el ordenador, con nombres raros y etiquetas a medias.

Escribes un artista y pulsas Enter. Cajón encuentra todo lo que es suyo mirando las etiquetas, las carpetas y los nombres de archivo («Burial», «Burial & Four Tet», «Burrial»…) y lo mete en la carpeta que le digas. Después te ayuda a escuchar, limpiar, curar y preparar esa música para pinchar. Los archivos que mueve o etiqueta se pueden deshacer con Ctrl+Z.

**[⬇ Descargar Cajón para Windows](https://github.com/jsmorenovallejo-ops/cajon/releases/latest/download/Cajon.exe)**

![Barrido por artista: variantes del nombre y archivos encontrados](docs/capturas/barrido.png)

**Ordenar**
- Barrido por artista, en toda la música o solo en una carpeta, con reglas y alias que se recuerdan.
- Bandeja de entrada de Soulseek (SoulseekQt, Nicotine+, slskd) que aplica tus reglas a lo que va llegando.
- Detector de FLAC y 320 falsos, con espectrograma, y de duplicados, para quedarte con la mejor versión.
- Etiquetas y carátulas: a mano o desde Discogs y MusicBrainz.

**Pinchar**
- BPM, tono (Camelot) y energía de cada canción.
- Cajones normales e inteligentes, y un vistazo a lo que ya tienes curado.
- Asistente de sets: te propone la siguiente canción según el tono, el BPM y la energía.
- Grid, memory cues y hot cues, con cues automáticos en los breaks y los drops.
- «Suena parecido»: encuentra canciones de tu biblioteca con un sonido similar.
- Exportación a rekordbox, Traktor, Serato y M3U8, y preparación de USB para CDJ. El grid y los cues van a rekordbox y Traktor.

![Grid y cues: onda de 3 bandas, pads de hot cues y memory cues](docs/capturas/grid-y-cues.png)

![Toda la música, con las columnas Curada y Cajones](docs/capturas/toda-la-musica.png)

Hecho con Python, PySide6 (Qt), NumPy, PyAV y SQLite. Todo se queda en tu ordenador: solo se conecta a internet si buscas etiquetas en Discogs o MusicBrainz, y al abrirse, para ver si hay una versión nueva (se puede desactivar).

Su interfaz imita iTunes 7–8 y Mac OS X Tiger/Leopard: barra unificada, pantalla LCD, botones Aqua de gel, filas con rayas, tema Graphite opcional y tipografía estilo Eurostile.

La interfaz tiene animaciones suaves al estilo Mac OS X: la barra de selección se desliza, las pantallas cambian con un fundido, el LCD funde sus mensajes y desplaza los títulos largos, el botón por defecto de los avisos «late» como en Aqua, el panel de vista previa sube y baja, la onda crece desde el centro y la curva de energía se dibuja sola. Hay un ejemplo en `docs/animaciones.gif`, y se pueden desactivar en *Ajustes → Apariencia*.

## Cómo abrirlo

**Opción 1: el `.exe`.** [Descarga `Cajon.exe`](https://github.com/jsmorenovallejo-ops/cajon/releases/latest/download/Cajon.exe) y ábrelo. Es un solo archivo portable para Windows de 64 bits y no necesita instalar nada. Como no está firmado, Windows puede avisar la primera vez: pulsa *Más información → Ejecutar de todas formas*. Todas las versiones están en [Releases](https://github.com/jsmorenovallejo-ops/cajon/releases).

**Opción 2: desde el código.** Haz doble clic en `Cajon.bat`. La primera vez crea el entorno de Python e instala las dependencias. Necesita Python 3.11 o superior.

**Al abrirlo** sale tu logo en grande con una barra que marca el porcentaje de carga. Mientras tanto, Cajón monta la interfaz, lee el índice, busca cambios en tus carpetas y prepara «Suena parecido». Cuando llega al 100 % entra en el programa con una animación suave. Si la primera vez tarda (por ejemplo, al indexar todo el ordenador), a los pocos segundos aparece **Entrar sin esperar** y el resto sigue cargando con el programa abierto.

**Para probar sin tocar tu música:**

```bash
.venv\Scripts\python.exe -m cajon --demo
```

Crea una biblioteca falsa con nombres feos tipo Soulseek (incluido un «LOSSLESS» falso para probar el espectrograma) y usa sus propios ajustes. Todo se guarda en `%LOCALAPPDATA%\Cajon\demo\`. También funciona con `Cajon.exe --demo`.

## Actualizaciones

Al abrirse, Cajón mira si hay una versión nueva publicada en [Releases](https://github.com/jsmorenovallejo-ops/cajon/releases). Si la hay, sale la ventana **Nueva actualización** con las novedades:

- **Actualizar ahora** la descarga, comprueba que es exactamente el archivo publicado y vuelve a abrir Cajón ya actualizado. Si está moviendo archivos, espera a que acabe.
- **Más tarde** no toca nada; te lo recordará la próxima vez que lo abras.

Tu música, tus cajones, tus sets y tus ajustes no cambian. Puedes mirarlo cuando quieras en el menú del engranaje → *Buscar actualizaciones…*, y quitar el aviso en *Ajustes → General*. La versión 1.0.0 no tenía este aviso: para pasar de ella a la 1.1.0 hay que descargarla una vez a mano.

## Cómo se usa

1. **Dile dónde buscar.** Tienes dos opciones:
   - **Indexar todo el ordenador**: busca audio en todos tus discos, incluidos los externos.
   - **Elegir una carpeta…**: solo las carpetas que tú digas.

   En los dos casos se saltan Windows, Archivos de programa, AppData, los juegos (Steam, Epic…), los audios de menos de 100 KB (sonidos del sistema) y los de **menos de 1 minuto** (samples de FL Studio, one-shots, loops), para que solo aparezcan canciones. Los dos límites se cambian en *Ajustes → Biblioteca*; con 0 s se indexa todo.

   En *Ajustes → Soulseek* indica tu carpeta de descargas; *Detectar automáticamente* encuentra Nicotine+ y SoulseekQt. Cajón indexa todo una vez y después solo vuelve a leer lo que ha cambiado.
2. **Barre un artista.** Escribe su nombre y pulsa Enter. Verás:
   - **Variantes encontradas**: cada forma distinta del nombre, con su recuento. Desmarca las que no sean de ese artista. Por ejemplo, «Burial Hex» sale desmarcada por defecto porque es otro artista.
   - **Resultados**, agrupados en **Seguro** (90 o más), **Probable** (70–89) y **Dudoso** (50–69, sin marcar). Cada uno lleva su puntuación y el motivo.
3. **Elige el destino y pulsa _Mover N canciones_.** La primera vez está activado *Solo simular*, así que te enseña lo que haría sin tocar nada.

La pareja artista → carpeta se guarda como **regla**. La próxima vez el destino ya aparece puesto, y la bandeja de Soulseek puede ordenarse sola con esas reglas.

## Ordenar una carpeta concreta

Además de trabajar con toda tu música, puedes ordenar **la carpeta que tú elijas** (Descargas, un disco externo, una carpeta de Soulseek…). Está en *Biblioteca → Ordenar una carpeta*.

- **Elegir carpeta…**: si no estaba indexada, Cajón la lee en ese momento (solo esa carpeta) y la recuerda en la lista de arriba.
- Te enseña los **artistas que hay dentro**, con cuántas canciones tiene cada uno y si son álbumes o canciones sueltas. Puedes desmarcar los que no quieras tocar.
- **Ordenar**: cada artista va a su carpeta, *aquí mismo* (`Carpeta\Artista\`) o *en otra* que elijas.
  - Los álbumes se mueven enteros, con carátula y `.cue`.
  - Los «feat.» van con el artista principal y las erratas se juntan con el nombre bueno («Burrial» → Burial), pero «Burial Hex» queda aparte.
  - Los recopilatorios se quedan juntos en «Varios artistas».
  - Lo que no tiene un artista claro no se toca.
  - Con simulación y Ctrl+Z, como siempre.
- **Barrer solo ahí**: en *Barrer artista* hay un selector **«en»**: *Toda la música*, una de tus carpetas o *Elegir carpeta…*. También funciona con clic derecho en un artista → *Barrer «X» solo en esta carpeta*.

## Reproducir: anterior, siguiente y volumen

Arriba, junto a la pantalla, están los botones **anterior**, **reproducir/pausa** y **siguiente**, y debajo la **barra de volumen**.

- *Siguiente* y *anterior* van por la lista que estás viendo, en el mismo orden en que la ves (Toda la música, un cajón, un set, las parecidas…). La fila del tema que suena se queda marcada.
- Si no suena nada, *reproducir* empieza por la canción seleccionada, o por la primera de la lista.
- Cuando acaba una canción, empieza sola la siguiente. Al llegar al final de la lista, para.
- **Volumen:** arrastra la barra o usa la rueda del ratón encima. El altavoz pequeño silencia (otro clic lo devuelve como estaba) y el grande lo pone al máximo. Cajón recuerda el volumen para la próxima vez.

## Vista previa: onda y espectrograma

Al escuchar una canción (doble clic o Espacio) aparece abajo un panel con:

- **La forma de onda** de toda la canción. La parte ya escuchada se ve más oscura. Haz clic o arrastra para saltar a cualquier punto.
- **El espectrograma** (botón *Espectro*), al estilo de Spek, con la frecuencia a la izquierda.
  - Marca con una línea discontinua dónde se corta el sonido.
  - Te da un veredicto, por ejemplo *Falso sin pérdida: corte en 16 kHz*, *Falso 320 kbps*, *Coherente* o *Parece sin pérdida auténtico*.
  - También muestra el pico, el RMS y si hay saturación.
- Los datos técnicos del archivo: formato, kHz, bits, kbps y duración.

Para ver la calidad sin escuchar, haz clic derecho en cualquier pista y elige *Analizar calidad (espectro)*.

Cómo se juzga la calidad: un MP3 o AAC corta los agudos con un filtro brusco que deja un «acantilado» en el espectro. Como referencia, 128 kbps corta hacia los 16 kHz, 192 hacia los 18–19 kHz y 320 hacia los 20 kHz, mientras que un FLAC auténtico llega a los 22 kHz. Si el corte cae poco a poco, como en una grabación antigua u oscura, Cajón lo dice y no lo marca como falso. Es una estimación: si dudas, mira el espectrograma.

## Calidad: el detector de falsos de toda la biblioteca

En *Herramientas → Calidad* pulsa **Analizar biblioteca**.

- Cajón escucha el principio y un trozo del medio de cada canción, en varios hilos a la vez. Puedes seguir usando la app mientras tanto.
- La primera vez lo analiza todo; después, solo lo nuevo o lo que haya cambiado.
- Muestra los **FLAC falsos** (convertidos desde MP3), los **320 falsos** (inflados desde 128) y las canciones sospechosas, cada una con su frecuencia de corte.
- El panel **Usuarios de Soulseek** dice cuántos falsos te ha pasado cada usuario, para que dejes de descargarle. Funciona si tu cliente guarda las descargas en carpetas por usuario; ese dato se conserva aunque muevas los archivos.
- **Mover a cuarentena** lleva los falsos a `Música\Cajón - Cuarentena`, carpeta que se puede cambiar en Ajustes. No se borra nada y se deshace con Ctrl+Z.

**En la bandeja de Soulseek**, cada descarga se analiza al llegar. Si es falsa, aparece en rojo con «Falso · no se moverá» y las reglas automáticas no la meten en tu biblioteca. Las dos cosas se activan o desactivan en *Ajustes → Soulseek*.

## Duplicados: quédate con la mejor versión

En *Herramientas → Duplicados* pulsa **Buscar duplicados**.

- Cajón reconoce la misma grabación **por cómo suena** gracias a una huella acústica propia, aunque los archivos tengan otro nombre, otras etiquetas u otro formato. Opcionalmente también agrupa los que tienen el mismo artista, título y duración.
- En cada grupo marca la **★ mejor versión** según su calidad real, no según lo que dice el archivo. Un FLAC auténtico gana a un 320, y un 320 auténtico gana a un FLAC falso.
- Las demás copias quedan marcadas para **cuarentena**. Como siempre, no se borra nada y se puede deshacer.

## DJ: BPM, tono y cajones

El mismo análisis de *Herramientas → Calidad* calcula también el **BPM** (con precisión de décimas), la **tonalidad** en notación Camelot (8A = La menor, 9B = Sol mayor…) y una **energía** del 1 al 10. Aparecen en *Toda la música*, en los cajones y en la vista previa.

- El BPM se ajusta al rango de un DJ: un dubstep a medio tiempo sale como 140 y no como 70, y un drum and bass sale como 174.
- Todo es una estimación hecha por Cajón sin librerías externas. Si dudas de una canción, compruébala con el oído.

En *DJ → Cajones*:

- **Crear automáticos**: genera de una vez cajones por BPM (122–125, 126–129…), por tono Camelot (1A…12B), por género y especiales: recién llegados, sin pérdida auténtico, energía alta y para calentar. Si los vuelves a crear, se sustituyen los automáticos anteriores y los tuyos no se tocan.
- **Cajones inteligentes**: los defines con reglas (BPM, tono, «compatible con 8A», género, artista, año, energía, formato, días desde que llegó, carpeta, sin falsos, orden y máximo de canciones). Se actualizan solos cuando llega música nueva.
- **Cajones normales**: tú eliges las canciones con clic derecho → *Añadir a cajón* desde cualquier lista.
- **Mezcla armónica**: al seleccionar una canción, se marcan en verde las que mezclan con ella (tono compatible y ±6 % de BPM). Con clic derecho → *Nuevo cajón: compatibles con…* creas un cajón con todas ellas.
- **Exportar**:
  - **Rekordbox** en XML: en Rekordbox, *Preferencias → Avanzado → rekordbox xml*.
  - **Traktor** en NML: *Import Playlist*.
  - **Serato**: escribe los crates «Cajón» en la carpeta `_Serato_`.
  - **M3U8**: para VirtualDJ, Engine DJ, djay y similares.
- **Preparar USB** (para los CDJ):
  - Eliges el USB, tu equipo (CDJ-3000, NXS2, NXS, CDJ-2000/900, Denon o «máxima compatibilidad») y los cajones.
  - Cajón **convierte solo lo que tu equipo no lee**: FLAC en un CDJ-2000NXS, o 96 kHz en equipos de 48 kHz. Lo pasa a AIFF (por defecto), a WAV o a MP3 320.
  - Escribe el **BPM y el tono dentro de cada copia** y conserva la carátula.
  - La sincronización es **incremental**: la siguiente vez solo copia lo nuevo y quita del USB lo que ya no esté en los cajones. Solo quita lo que puso Cajón; tus archivos no se tocan.
  - **Comprueba** cada copia y cada conversión.
  - **Avisa** si el USB está en un formato que tu CDJ no lee (NTFS, o exFAT en equipos antiguos), si no hay espacio o si hay canciones sin analizar.
  - Crea una lista `.m3u8` por carpeta y un `rekordbox.xml` con las rutas del USB, para importarlo en rekordbox y exportarlo con formas de onda.
  - Los formatos de cada equipo están sacados de sus especificaciones. Si tienes un firmware antiguo, compruébalo en su manual.
- **Volcar a carpetas**: copia los cajones que marques a carpetas reales (`USB\Carpeta\Cajón\`), con la opción de poner el BPM y el tono delante del nombre (`124 8A - Artista - Título`) para que salgan ordenados en los CDJ. Avisa si no cabe en el USB, no toca tus originales y se deshace desde el Historial.

## Qué tienes ya curado

En *Biblioteca → Toda la música* (y en *Sin etiquetas*) hay dos columnas:

- **Curada**: visto verde si la has añadido tú a algún cajón o set. Haz clic en la cabecera para poner juntas las curadas o las que te faltan. Arriba sale cuántas llevas.
- **Cajones**: todos los cajones y sets donde está. Primero los que has puesto tú y después, los cajones inteligentes en los que entra por sus reglas (en gris si solo está por reglas: eso no cuenta como curada). Pasa el ratón por encima para ver la lista completa con sus carpetas.

Para añadir canciones, clic derecho → **Añadir a cajón** o **Añadir a un set** en cualquier lista. En la **Bandeja de entrada** de Soulseek tienes además el botón **Añadir a cajón** arriba: selecciona las descargas (Ctrl o Mayús para varias; una carpeta cuenta como todas sus canciones) y elige dónde van. Si después Cajón mueve el archivo (por una regla o un barrido), sigue en sus cajones y sets.

## Grid y cues

En *DJ → Grid y cues*, o con clic derecho → **Grid y cues…** en cualquier canción. Es un deck como el de rekordbox: arriba la onda de 3 bandas (graves en azul, medios en naranja, agudos en blanco), con el grid y los cues; abajo la lista de canciones. Al elegir una, Cajón la escucha entera y prepara:

- **El grid**: el BPM exacto (prefiere BPM enteros, como salen del DAW) y dónde cae el **1** de cada compás (en rojo, con el número de compás encima).
- **La estructura**: intro, tema, breaks y outro, ajustados a frases de 8 compases. Se ve como una franja de colores sobre la onda y en la vista general.
- **Cues automáticos**: *Inicio* (primer 1), *Groove* (donde arranca el tema tras el intro), *Break*, *Drop*, *Outro* y *Mix out* (32 compases antes del final). Se crean como **memory cues** y, en el mismo orden, como **hot cues A–H**, con los colores de rekordbox.

**Retocar el grid**
- **Poner el 1 aquí (G)**: pon el cabezal en el bombo del 1 y pulsa G.
- Mueve todo el grid 10 ms o 1 ms (o con las teclas `[` `]`, o **Alt+arrastrar** sobre la onda).
- **½ tiempo**, por si cayó en el contratiempo; **El 1 antes / después**, para cambiar qué tiempo es el 1.
- BPM con dos decimales, ×2 y ÷2. Al cambiarlo, el compás que estás mirando se queda clavado.
- **Metrónomo (T)**: un clic en cada tiempo, más agudo en el 1, para comprobarlo de oído.
- **Bloquear**: así ningún recálculo lo toca.

**Cues**
- **CUE** funciona como en un CDJ: en pausa marca el punto; sonando, vuelve a él y para.
- Pads **A–H**: clic para saltar (o para ponerlo, si está libre). **Mayús+1…8** lo pone donde estás. Con clic derecho: renombrar, cambiar el color o borrar.
- **M** añade un memory cue. Doble clic en su nombre para renombrarlo.
- Con **Cuantizar (Q)**, todo cae justo en el tiempo más cercano.
- **Auto** rehace los cues automáticos sin tocar los tuyos.

Todo se guarda solo y **Ctrl+Z** deshace el último retoque. **Preparar toda la lista** (o clic derecho con varias canciones → *Preparar grid y cues*) lo hace con muchas canciones a la vez, en segundo plano, sin tocar lo que ya hayas ajustado. Los archivos de audio no se modifican nunca.

**Llevarlo a tu software de DJ:** el grid y los cues salen en la exportación a **rekordbox (XML)** y a **Traktor (NML)** de *Cajones*, y en el `rekordbox.xml` del USB. En rekordbox, importa el XML (*Preferencias → Avanzado → Base de datos → rekordbox xml*), arrastra la lista a tu colección y exporta al USB como siempre: los CDJ verán el grid y los cues. Serato todavía no.

| Tecla (con el deck seleccionado) | Acción |
|---|---|
| Espacio · Enter | Play/pausa · CUE |
| ← / → (Mayús: compás) · Re Pág / Av Pág | 1 tiempo · 8 compases |
| 1–8 · Mayús+1–8 | Saltar al hot cue · ponerlo aquí |
| M · Supr | Añadir memory cue · borrar el seleccionado |
| G · `[` `]` (Mayús: 1 ms) | Poner el 1 aquí · mover el grid 5 ms |
| Q · T · + / − | Cuantizar · metrónomo · zoom |
| ↑ / ↓ | Canción anterior / siguiente de la lista |

## Suena parecido

En *DJ → Suena parecido*, o con clic derecho → **Buscar parecidas a esta** en cualquier lista:

- La primera vez pulsa **Analizar mi biblioteca**. La pantalla enseña cuánto lleva y, al acabar, sale la lista de canciones analizadas. Haz clic en una (o usa el buscador de arriba, o **Sorpréndeme** para una al azar) y verás las que suenan parecido. Si estaba sonando una canción ya analizada, empieza directamente por esa.
- Cajón compara la **huella de sonido** de cada canción: el timbre (cómo suena: brillo, textura, graves), el ritmo (densidad y pulso), la energía y la armonía. La saca en el mismo análisis de *Calidad*.
- Te enseña las canciones de tu biblioteca que suenan más parecido, con un **porcentaje** y el **porqué**: «timbre muy parecido · mismo tempo · tono compatible · mismo estilo».
- Puedes filtrar por tempo cercano (±6 %), tono compatible o incluir al mismo artista, y buscar solo dentro de un cajón o de una carpeta.
- **Parecidas a esta** sigue tirando del hilo desde cualquier resultado; **Atrás** vuelve por el recorrido y **Otra canción** te devuelve a la lista.
- Si solo se le parecen canciones del mismo artista, te las enseña igualmente y te lo dice. Si los filtros no dejan ninguna, te lo explica en vez de dejar la lista vacía.
- **Crear cajón con estas** guarda la de partida y las 40 más parecidas, listas para exportar o llevar al USB.

«Parecido» es relativo a tu biblioteca: cuanta más música analizada tengas, mejores serán los resultados.

## Asistente de sets

En *DJ → Sets*, crea un set con una **curva de energía** (calentar, peak time, viaje completo, cierre o plana) y el número de canciones que quieres.

- **Para empezar**: busca la primera canción. Arriba aparecen las que tienen la energía que pide la curva al principio.
- **Siguiente canción**: Cajón puntúa las candidatas. El tono compatible pesa un 45 %, el BPM cercano (también a doble o mitad de tempo) un 35 % y la energía objetivo un 20 %. Además evita repetir el mismo artista seguido. Cada sugerencia explica el motivo, por ejemplo «8A→9A · +1,2 % BPM · energía 7 (objetivo 7)».
- **Autocompletar**: monta el resto del set de una vez, buscando la mejor secuencia completa y no solo la mejor canción de cada paso. Con clic derecho → *Rehacer desde aquí* vuelve a generar a partir de la canción que elijas.
- **La curva** dibuja la energía real (azul), la objetivo (discontinua) y el BPM (gris). Cada transición sale en verde (mezcla bien), amarillo (aceptable) o rojo (choque).
- Los sets se guardan como cajones, así que se **exportan** a Rekordbox, Traktor, Serato o M3U8, o se llevan al **USB** con un clic.

## Editar propiedades y carátula

Clic derecho en cualquier canción → **Editar propiedades…** (o **Ctrl+I**). Es la ventana de información de iTunes, con tres pestañas:

- **Resumen**: formato, duración, tasa de bits, muestreo, tamaño, ubicación y lo que sabe Cajón de ella (calidad real, BPM, tono y energía analizados).
- **Información**: título, artista, artista del álbum, álbum, compositor, género, año, pista y disco («3 de 12»), BPM, tono, sello, número de catálogo y comentarios. Si el BPM o el tono están vacíos, se ve en gris lo que calculó Cajón. El tono se escribe como quieras: `8A`, `Am`, `F#m`, `La menor`… Si corriges el BPM o el tono, Cajón también lo usa en cajones, sets y exportaciones.
- **Carátula**: arrastra una imagen encima (desde el Explorador o desde el navegador), pégala con **Ctrl+V**, elígela con **Elegir imagen…**, quítala o guárdala como archivo. Se guarda dentro de la canción como JPEG de hasta 1000 × 1000 px, que leen bien Rekordbox, Serato, los CDJ y el móvil.

**Anterior / Siguiente** guardan y pasan a la canción de arriba o de abajo de la lista sin cerrar la ventana. Con **varias canciones seleccionadas** se editan todas a la vez: solo se escriben los campos que toques, y los que dicen «Varios» se quedan como estaban. La miniatura de la carátula sale también en la vista previa; haz clic en ella para cambiarla.

Funciona con MP3, FLAC, M4A/ALAC, OGG/Opus, WAV y AIFF. Si la canción está sonando, se para un instante para guardar y sigue donde iba. Todo queda en el *Historial* y **Ctrl+Z lo deshace**, carátula incluida.

## Etiquetas automáticas (Discogs / MusicBrainz)

En *Herramientas → Etiquetas*, o con clic derecho → *Buscar etiquetas (Discogs)…* desde cualquier lista:

1. Cajón agrupa por disco (carpeta). Los archivos sueltos se buscan uno a uno. Saca qué buscar de las etiquetas o, si no hay, del nombre de la carpeta: `Burial_-_Untrue-(HDB013)-WEB-2007-XXX` → «Burial – Untrue».
2. Busca el disco y elige el que mejor encaja comparando el artista, el título, el número de pistas y las duraciones. Si no es el bueno, puedes elegir otra edición en la lista.
3. Empareja cada archivo con su pista y te enseña **en azul lo que cambiaría** (al pasar el ratón, lo que había antes). Marca o desmarca archivos.
4. **Aplicar** escribe título, artista, pista (n/total), álbum, artista del álbum, año, **sello**, **número de catálogo**, estilo y, si quieres, la **carátula** (solo si no tenía). Funciona con MP3, FLAC, M4A, AIFF y WAV. **Ctrl+Z lo deshace** y deja cada campo como estaba.

**Discogs** necesita un **token personal gratuito**: en discogs.com ve a *Ajustes → Desarrolladores → Generar nuevo token* y pégalo en *Ajustes → General*. Se guarda solo en tu ordenador y solo se envía a Discogs. Sin token, Cajón usa **MusicBrainz**, que no pide cuenta.

## Arrastrar canciones fuera de Cajón

Pulsa sobre una canción en cualquier lista y **arrástrala** a donde la quieras: el escritorio, una carpeta del Explorador, tu DAW (Ableton, FL Studio…) o tu programa de DJ (rekordbox, Serato, Traktor, VirtualDJ…).

- Siempre es una **copia**: el original se queda donde está, aunque lo sueltes en el mismo disco. (Los DAW y las apps de DJ normalmente no copian el archivo: solo lo enlazan.)
- Para arrastrar varias, selecciónalas antes (Mayús o Ctrl + clic) y arrastra cualquiera de ellas: van todas.
- En *Buscar artista*, un disco arrastra su carpeta entera, y la cabecera de un grupo arrastra todo el grupo.

## Eliminar canciones

El botón **Eliminar** (en *Toda la música*; también con la tecla Supr y con clic derecho en cualquier lista) envía las canciones a la **Papelera de reciclaje de Windows**, de donde puedes recuperarlas.

Si están en un USB o en una unidad de red, donde Windows no tiene papelera, Cajón avisa de que se borrarían para siempre y pide una confirmación aparte.

## Qué hace con los archivos

- **Álbumes enteros.** Si el 80 % o más de las pistas de una carpeta son del artista, mueve la carpeta completa con su `cover.jpg`, `.cue`, `.log`, `.nfo`… Además:
  - Sube de `CD1`/`CD2` a la carpeta del álbum.
  - Si la carpeta ya se llama como el artista, vuelca su contenido en el destino.
- **Archivos sueltos.** Los mueve solos, sin arrastrar la carpeta en la que están.
- **Nunca borra un archivo.**
  - En el mismo disco, renombra (es instantáneo).
  - Entre discos distintos, copia, comprueba el hash y solo entonces quita el original.
- **Choques de nombre en el destino:**
  - Si el archivo es idéntico, lo salta y lo marca como duplicado.
  - Si es distinto, te pregunta qué hacer: conservar el de más calidad (FLAC > WAV/AIFF > MP3 320 > V0…), renombrar con « (2)» o saltar. El archivo que se sustituye no se borra: va a `_Reemplazados por Cajón`.
- **Deshacer.** Cada lote queda en el historial. Ctrl+Z deshace el último, y desde *Historial* puedes deshacer cualquiera, aunque hayas cerrado la app.
- **Soulseek.**
  - No toca nunca la carpeta de incompletos ni los archivos modificados hace menos de 60 s, porque pueden estar descargándose.
  - Te avisa si un movimiento saca música de tus carpetas compartidas.
- **Windows.** Admite rutas de más de 260 caracteres. Corrige los caracteres prohibidos y nombres reservados como `CON` o `NUL`, y funciona con japonés, cirílico, etc.

## Cómo decide qué es de quién

Las pistas se buscan en este orden, de más a menos fiable: **etiquetas** → **carpetas** → **nombre de archivo**.

- Compara los nombres sin mayúsculas ni tildes: Björk = Bjork y The Prodigy = Prodigy.
- No elimina el dakuten japonés (ド ≠ ト).
- Limpia los nombres típicos de Soulseek: `_`, números de pista (`01 -`, `A1.`, `1-03`), `-WEB-2007-GRUPO`, `[320]`, `(FLAC)`.
- Reconoce las colaboraciones: `&`, `feat.`, `ft.`, `vs`, `x`, `with`… «AC/DC» sigue contando como un solo artista.
- Compara palabras completas, así que «Low» no coincide con «Yellow».
- Los nombres de cuatro letras o menos tienen que coincidir exactamente.
- Admite erratas como «Burrial» o «Aphex Twinn», con una tolerancia que se ajusta con el deslizador.
- Los **alias** se definen en *Reglas y alias*, por ejemplo `MF DOOM = Viktor Vaughn = King Geedorah`. Al barrer uno, se buscan todos.
- Si la etiqueta dice claramente otro artista, el archivo nunca pasa de «Dudoso».

## Atajos

| Tecla | Acción |
|---|---|
| Ctrl+F | Ir al buscador |
| Enter | Barrer / confirmar |
| Espacio · doble clic | Escuchar (empieza a un cuarto de la canción); clic en la onda para saltar |
| Esc | Parar la escucha |
| Ctrl+→ / Ctrl+← | Siguiente / anterior tema de la lista (también las teclas multimedia del teclado) |
| Ctrl+↑ / Ctrl+↓ | Subir / bajar el volumen |
| Ctrl+I | Editar propiedades y carátula de lo seleccionado |
| Ctrl+Z | Deshacer el último lote |
| Ctrl+R | Volver a indexar |
| Supr | Quitar de la selección (no borra nada) |

## Dónde guarda sus datos

En `%APPDATA%\Cajon\` están los ajustes (`ajustes.json`) y la base de datos (`cajon.db`), que guarda el índice, el historial, las reglas y los alias. Puedes abrir esa carpeta desde el menú del engranaje.

## Para desarrolladores

```bash
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

Tests del motor de coincidencias y de mover/deshacer:

```bash
.venv\Scripts\python.exe -m pytest
```

Prueba completa de la interfaz sobre una biblioteca falsa; guarda capturas en `_smoke\capturas`:

```bash
.venv\Scripts\python.exe tools\ui_smoke.py _smoke
```

Generar `dist\Cajon.exe`:

```bash
.venv\Scripts\python.exe tools\build_exe.py
```

Publicar una versión:

1. Cambia el número en `cajon/__init__.py` y añade su apartado en `NOVEDADES.md` (las líneas con guion salen en la ventana de actualización).
2. Sube el código y una etiqueta con ese número:

```bash
git push origin main
git tag v1.2.0
git push origin v1.2.0
```

GitHub compila `Cajon.exe`, pasa las pruebas, comprueba que arranca y que una versión antigua se actualiza a él (`tools/update_test.py`) y, solo si todo va bien, publica la release. Subir código sin etiqueta no avisa a nadie.

```
cajon/
  normalize.py   limpieza de nombres (Soulseek, tildes, créditos, números de pista)
  matcher.py     motor de coincidencias y catálogo en memoria
  mover.py       unidades (álbum/archivo), plan, ejecución verificada y deshacer
  index.py       indexador incremental (solo relee lo que cambia)
  db.py          SQLite: índice, historial, reglas, alias
  soulseek.py    detección de Nicotine+/SoulseekQt, bandeja y reglas automáticas
  analysis.py    onda, espectrograma y estimación de calidad (corte de frecuencias), en streaming
  decode.py      decodificación rápida con PyAV/FFmpeg (cualquier formato, con salto)
  fingerprint.py huella acústica propia para reconocer la misma canción
  quality.py     análisis por lotes, duplicados, mejor versión y usuarios de Soulseek
  demo.py        biblioteca de prueba
  updater.py     buscar, comprobar e instalar versiones nuevas
  ui/            interfaz Qt (tema Aqua/Graphite, LCD, hojas, vistas)
  assets/fonts/  Saira Semi Condensed y Michroma (SIL Open Font License)
tests/           pytest
tools/           biblioteca falsa, prueba de la interfaz, generar el .exe
```

**Logo.** El logo de corsa está en `cajon/assets/logo_original.png`. `tools/make_logo.py` le quita el fondo blanco y genera `logo.png`, que se usa como icono de la app y del `.exe` y como marca de agua. La opacidad de la marca de agua se cambia en *Ajustes → Apariencia* (0 % la quita).

**Tipografías.** *Saira Semi Condensed* (Omnibus-Type) para la interfaz y *Michroma* (Vernon Adams, inspirada en Microgramma, la predecesora de Eurostile) para la LCD y las cabeceras. Las dos tienen licencia SIL OFL; las licencias están en `cajon/assets/fonts/`. Si tienes Eurostile instalada, puedes elegirla en *Ajustes → Apariencia*.

## Ideas para más adelante

- Editor de etiquetas por lotes.
- Ordenar por sello, año o género, con consulta opcional a Discogs/MusicBrainz.
