# ps3theme2wallpaper

Convierte un tema dinámico de PS3 (`.p3t`) en un fondo web para Wallpaper Engine que reproduce la escena 3D
en tiempo real y ejecuta el script original del tema.

*[Read in English](README.md)*

![La ventana del conversor tras instalar dos temas en Wallpaper Engine](docs/window.png)

![Un tema dinámico convertido funcionando como fondo](docs/wallpaper.jpg)

## Ejecutable (Windows)

`release\PS3toWallpaperEngine.exe`: un solo fichero, no necesita Python. Doble clic para abrir la ventana.

Requisitos en el equipo del usuario:
- La carpeta **dev_flash** de un firmware de PS3 instalado (por ejemplo, RPCS3 con el firmware oficial). La herramienta
  la busca sola en las ubicaciones habituales de RPCS3 en todas las unidades; si no, se elige con «Examinar…».
- **Wallpaper Engine** (se detecta en todas las bibliotecas de Steam) o una carpeta de destino.
- Microsoft Edge o Google Chrome, solo para generar la vista previa del fondo.

Modo sin ventana:
```
PS3toWallpaperEngine.exe --convert tema.p3t [otro.p3t …] [--out carpeta] [--firmware dev_flash] [--lang es|en|fr|de|it|pt|ja] [--log fichero] [--no-preview]
```
Sin `--out`, instala en Wallpaper Engine.

Para regenerar el exe: `powershell -ExecutionPolicy Bypass -File tools\build_exe.ps1`.

El exe no está firmado: Windows SmartScreen puede avisar la primera vez («Más información → Ejecutar de todas formas»),
y algunos antivirus marcan por error los ejecutables de PyInstaller.

## Qué NO incluye

Ningún tema, textura, modelo ni script de Sony o de terceros, ni código del firmware: los shaders se traducen al
convertir a partir del firmware de cada usuario. Úsalo solo con temas que tengas.

## Uso con ventana

Doble clic en **`PS3toWallpaperEngine.bat`** (o `python app.py`):

1. Comprueba la carpeta **dev_flash** del firmware (se detecta sola si usas RPCS3).
2. **Añadir temas .p3t…** (uno o varios).
3. Elige destino: **Instalar en Wallpaper Engine** (se detecta en tus bibliotecas de Steam) o una carpeta.
4. **Convertir**. Cada fondo se genera con una vista previa real y aparece en «Instalados» de Wallpaper Engine.
   Cuando el botón dice **Listo**, ya está todo convertido; al añadir otro tema vuelve a decir **Convertir**.

Solo sustituye carpetas creadas por esta herramienta; si ya existe otra con el mismo nombre, usa uno nuevo.

**Idiomas:** español, English, Français, Deutsch, Italiano, Português y 日本語. Arranca en el idioma de Windows y se
cambia con el selector de la ventana. Los textos están en `ps3theme/i18n.py`. La elección, el firmware y el destino
se recuerdan en `%APPDATA%\ps3theme2wallpaper\settings.json`.

## Uso por línea de comandos

```
python build.py "ruta\al\tema.p3t" "carpeta_salida" [--title "Nombre"] [--firmware dev_flash]
```

Después, copia `carpeta_salida` a
`C:\Program Files (x86)\Steam\steamapps\common\wallpaper_engine\projects\myprojects\<nombre>`
o ábrela en Wallpaper Engine con «Abrir fondo → Abrir desde archivo» eligiendo su `index.html`.

Requisitos: Python 3 con Pillow.

## Qué hace

| Paso | Módulo |
|---|---|
| Contenedor P3TF/RAFO, árbol de la escena | `ps3theme/cxml.py` |
| Texturas GTF (DXT1/3/5, ARGB8, B8), el decodificador JPEG del firmware, imágenes GIM | `ps3theme/images.py` |
| Geometría PLAYSTATION Edge (índices comprimidos, flujos, skinning) | `ps3theme/edge.py` |
| Esqueletos ES01 y animación Edge EA03 | `ps3theme/anim.py` |
| Script VSMX | `ps3theme/vsmx.py` |
| Motor en el navegador: VM del script + WebGL2 | `runtime/raf.js`, `runtime/raf_gl.js`, `runtime/index.html` |

`index.html?t=5&shot=1` avanza 5 s la escena y pinta un único fotograma (capturas); `?noscript` la muestra sin script.

## Fuentes de los formatos

- Índices Edge: algoritmo de FiveFury (Hancapo/fivefury, Unlicense).
- Contenedor, ES01 y EA03: especificación de jwfeniello/dynamicthemer (`docs/formats.md`, `docs/ea03-format.md`);
  implementación propia.
- VSMX: tabla de opcodes de RCOMage (`src/vsmx.c`) y semántica de dynamicthemer.

## Shaders y luz: los del firmware

Requiere la carpeta `dev_flash` de un firmware de PS3 instalado (se busca sola en las ubicaciones habituales de RPCS3,
o `--firmware <ruta>`). De `vsh/resource/qgl/raf.qrc` se extraen los
programas de fragmentos del motor RAF (las 16 variantes `_gen_ubber1_XXXX.fpo` y `sce01.fpo`) y `ps3theme/rsxfp.py`
traduce su microcódigo RSX a GLSL instrucción a instrucción. El programa de vértices es una réplica de `vert0.vpo`.

Nada está ajustado a ojo: todo sale del código del motor RAF del firmware o de capturas RSX de RPCS3 con temas reales y
con temas de prueba hechos a propósito:

- **Uniformes de luz.** `_Material` = tinte (color del actor) + columnas fijas (1, 0.7, 40, 0) / (0, 6, 0, 0) /
  (0.12, 3, 0, 0). `_LightingMisc` = ambiente (suma de luces tipo 2), color de la luz principal SIN escalar, brillo 1.
  `_SpotLight` = posición, atenuación, posición+dirección, especular blanco. `_UVTransform` = (offset.xy, scale.xy).
- **Tipos de textura.** El `type` de una textura es su ranura: 0 ColorMap, 1 NormalMap, 2 SpecularMap, 3 segundo
  NormalMap (sustituye al tipo 1), 4 ReflectionMap, 5 DiffuseWarp. Máximo 4 texturas por material. Las ranuras vacías
  usan las del firmware: blanca 32×32 (color y especular) y rampa 64×16 = floor(x·255/63) (DiffuseWarp).
- **Programa.** Un efecto `pure_texture` usa la variante `0000`; uno `sce01`, `sce01.fpo`; cualquier otro
  (`basic_lighting`) elige la variante por las ranuras llenas: +1 NormalMap, tipo 3 → 3, +4 ReflectionMap, +8 luz
  (siempre). El nombre de la variante son sus bits 1, 2, 4, 8 como `1`/`0`.
- **Estado del efecto.** Se buscan en el nombre (en minúsculas): `alpha_0` (sin mezcla ni prueba alfa), `alpha_1`
  (por defecto), `alpha_add` (mezcla ONE/ONE), `depth_0` (sin prueba ni escritura de profundidad), `depth_1` (por
  defecto). Por defecto: profundidad LEQUAL con escritura, prueba alfa GREATER 0, mezcla SRC_ALPHA/ONE_MINUS_SRC_ALPHA.
  `edge_lit` lo lee el firmware pero no lo usa al dibujar. Caras traseras fuera (frontal = CCW).
- **Orden de dibujo.** Primero los actores sin `zsort`, en el orden del fichero; luego los `front_to_back` (el más
  cercano primero); luego los `back_to_front` (el más lejano primero). La profundidad se toma en la dirección de la
  cámara; a igual profundidad se conserva el orden del fichero.
- **Transformaciones.** Matriz del actor = traslación · Rz · Ry · Rx · escala (primero X).
- **Cámara.** `type` 0 es una cámara en perspectiva (`yfov` = ángulo vertical); `type` 1 es ortográfica, con `ymag` =
  el alto total de la vista. Las dos son 16:9, con `znear`/`zfar` llevados a −1…1.
- **Texturas.** Los niveles mip del propio GTF (sin generar); siempre WRAP con LINEAR_MIPMAP_NEAREST / LINEAR. El
  firmware ignora los atributos `wrap_*` y `*_filter` del tema. Se decodifican texturas reordenadas (orden Z), el pitch
  de las lineales y el remap de canales. El firmware solo acepta texturas GTF B8, A8R8G8B8 y DXT1/3/5; cualquier otro
  formato (los de 16 bits incluidos) impide que el tema cargue, así que la herramienta también lo rechaza.
- **Memoria de texturas.** El firmware reserva 15 MiB para las texturas de un tema. Si necesita más, el tema no carga en
  la consola, y la herramienta lo avisa.
- **Texturas JPEG (`ext 0`).** Se decodifican como lo hace el `cellJpgDec` del firmware en el PPU, byte a byte: la IDCT
  AltiVec de Sony, croma replicada (sin suavizar) y una conversión YCbCr → RGB AltiVec, alfa 255. Baseline y
  progresivo, cualquier submuestreo de croma, escala de grises y marcadores de reinicio, comprobados uno a uno contra
  el firmware. Una imagen cuadrada de lado potencia de 2 recibe la cadena de mips del propio firmware (medias de 2×2);
  cualquier otro tamaño, un solo nivel. El firmware no tiene otro decodificador para estas texturas, así que lo que no
  sea JPEG se rechaza.
- **API de script.** Todo lo que el firmware ofrece a los scripts de los temas: los `set…` de `Actor` / `Camera` /
  `Light` (con interpolación temporizada lineal o Bézier), peso/velocidad/tiempo de animación y `getAnimIndex`,
  `IntervalTimer`, `OneShotTimer`, `Date`, `System` y lo que el firmware añade a `Math` (`dot`, `cross`, `normalize`,
  `lerp`, `len`, `clamp`, `rand01`, `rand11`) con sus reglas de vectores float32.
- **Vértices.** Cada atributo Edge dice a qué entrada RSX va; `vert0` lee posición (0), normal (2), color (3), UV (8)
  y tangente (14). Sin color, vale (1, 1, 1, 1).

Lo que ningún tema real usa (texturas JPEG, grupos de `zsort` mezclados, formatos rechazados, el límite de memoria de
texturas) se comprobó con temas de prueba hechos a propósito, capturados con el firmware de la consola en RPCS3.

## Licencia

[MIT](LICENSE). PlayStation y PS3 son marcas de Sony Interactive Entertainment; Heavy Rain, de sus respectivos
propietarios; Wallpaper Engine es un producto de Wallpaper Engine Team. Este proyecto no está afiliado a ninguno de ellos
ni cuenta con su aprobación.
