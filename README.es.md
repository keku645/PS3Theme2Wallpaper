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
| Texturas GTF (DXT1/3/5, ARGB8) e imágenes GIM | `ps3theme/images.py` |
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
programas de fragmentos del motor RAF (`_gen_ubber1_XXXX.fpo`) y `ps3theme/rsxfp.py` traduce su microcódigo RSX
a GLSL instrucción a instrucción. El programa de vértices es una réplica de `vert0.vpo`.

Medido en una captura RSX de RPCS3 con el tema real en el XMB:
- `_Material` = tinte (color del actor) + columnas fijas (1, 0.7, 40, 0) / (0, 6, 0, 0) / (0.12, 3, 0, 0).
- `_LightingMisc` = ambiente (suma de luces tipo 2), color de la luz principal SIN escalar, brillo 1.
- `_SpotLight` = posición, atenuación, posición+dirección, especular blanco.
- Texturas por defecto: rampa `DiffuseWarp` 64×16 = floor(x·255/63) y especular 32×32 blanco.
- Mezcla SRC_ALPHA/ONE_MINUS_SRC_ALPHA; `depth_0` = sin prueba ni escritura de profundidad; caras traseras fuera.

## Pendiente de verificar contra la consola

- Tipos de textura distintos de 0 (color) y 1 (normales en espacio objeto): el firmware tiene ranuras para
  normales en espacio tangente, especular, reflexión y rampa propia, pero falta la correspondencia tipo→ranura.
- Efectos que no aparecen en Heavy Rain (`edge_lit`, `alpha_add`, `alpha_0`): estado de mezcla y valores de borde.
- Rotación de actores (orden Euler asumido X→Y→Z) y color de vértice (semántica Edge 9).
- Texturas RSX reordenadas (no-LN) en formatos sin comprimir: implementado, no probado con un tema real.

## Licencia

[MIT](LICENSE). PlayStation y PS3 son marcas de Sony Interactive Entertainment; Heavy Rain, de sus respectivos
propietarios; Wallpaper Engine es un producto de Wallpaper Engine Team. Este proyecto no está afiliado a ninguno de ellos
ni cuenta con su aprobación.
