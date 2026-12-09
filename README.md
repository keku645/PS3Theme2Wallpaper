# ps3theme2wallpaper

Turns a PS3 dynamic theme (`.p3t`) into a live web wallpaper for [Wallpaper Engine](https://store.steampowered.com/app/431960/Wallpaper_Engine/).
The 3D scene is rendered in real time with WebGL2 and the theme's original script runs in a small VSMX virtual
machine, so rain, lights, animations and camera behave as they do on the console.

*[Leer en español](README.es.md)*

![The converter window after installing two themes into Wallpaper Engine](docs/window.png)

![A converted dynamic theme running as a wallpaper](docs/wallpaper.jpg)

## Download

Grab `PS3toWallpaperEngine.exe` from [Releases](../../releases). It is a single file and does not need Python.
Double-click it to open the window.

What you need:
- The **dev_flash** folder of an installed PS3 firmware, e.g. RPCS3 with the official firmware installed.
  The tool looks for it in the usual RPCS3 locations on every drive; if it isn't found, pick it with **Browse…**.
- **Wallpaper Engine** (found automatically in all your Steam libraries) or any output folder.
- Microsoft Edge or Google Chrome, only to render the wallpaper's preview image.

The exe is not code-signed. Windows SmartScreen may warn you the first time (**More info → Run anyway**), and some
antivirus programs wrongly flag PyInstaller executables.

## Usage

1. Check the **dev_flash** firmware folder (detected automatically if you use RPCS3).
2. **Add .p3t themes…** (one or several).
3. Choose where the wallpapers go: **Install in Wallpaper Engine** or **Save to a folder**.
4. **Convert**. Each wallpaper gets a real preview and shows up under **Installed** in Wallpaper Engine.
   When the button says **Done**, everything has been converted; adding another theme switches it back to **Convert**.

The tool only overwrites folders that it created itself. If another folder already uses the same name, it picks a new one.

**Languages:** Español, English, Français, Deutsch, Italiano, Português and 日本語. The tool starts in your Windows
language, and you can switch with the selector in the window. Your language, firmware path and destination are saved in
`%APPDATA%\ps3theme2wallpaper\settings.json`.

### Command line

```
PS3toWallpaperEngine.exe --convert theme.p3t [other.p3t …] [--out folder] [--firmware dev_flash] [--lang es|en|fr|de|it|pt|ja] [--log file] [--no-preview]
```

Without `--out`, the wallpapers are installed into Wallpaper Engine.

## What is NOT included

No themes, textures, models or scripts from Sony or anyone else, and no firmware code. The shaders are translated at
conversion time from each user's own firmware. Only use themes you own.

## Running from source

Requirements: Python 3 with Pillow.

- Window: double-click `PS3toWallpaperEngine.bat`, or run `python app.py`.
- Converter only:
  ```
  python build.py "path\to\theme.p3t" "output_folder" [--title "Name"] [--firmware dev_flash]
  ```
  Then copy `output_folder` to
  `C:\Program Files (x86)\Steam\steamapps\common\wallpaper_engine\projects\myprojects\<name>`,
  or open it in Wallpaper Engine with **Open Wallpaper → Open from File** and pick its `index.html`.
- Build the exe: `powershell -ExecutionPolicy Bypass -File tools\build_exe.ps1`. This uses PyInstaller in a local
  virtual environment and writes to `release\`.

`index.html?t=5&shot=1` advances the scene by 5 seconds and draws a single frame, which is useful for screenshots.
`index.html?noscript` shows the scene without running the theme script.

## How it works

| Step | Module |
|---|---|
| P3TF/RAFO container and scene tree (CXML) | `ps3theme/cxml.py` |
| GTF textures (DXT1/3/5, ARGB8, B8, swizzled and linear), the firmware's JPEG decoder, GIM images | `ps3theme/images.py` |
| PLAYSTATION Edge geometry (compressed indices, vertex streams, skinning) | `ps3theme/edge.py` |
| ES01 skeletons and Edge EA03 animation | `ps3theme/anim.py` |
| VSMX script (parser and disassembler) | `ps3theme/vsmx.py` |
| RSX fragment program → GLSL translator | `ps3theme/rsxfp.py` |
| Firmware detection, Wallpaper Engine detection, preview, install | `ps3theme/install.py` |
| Browser runtime: script VM + WebGL2 renderer | `runtime/raf.js`, `runtime/raf_gl.js`, `runtime/index.html` |

### Shaders and lighting come from the firmware

The tool reads `vsh/resource/qgl/raf.qrc` from the firmware's `dev_flash`, extracts the RAF engine's fragment programs
(the 16 `_gen_ubber1_XXXX.fpo` variants and `sce01.fpo`), and `ps3theme/rsxfp.py` translates their RSX microcode to GLSL
instruction by instruction. The vertex program is a port of `vert0.vpo`.

Nothing was tuned by eye. Everything below was read from the firmware's RAF engine code or measured in RSX captures
from RPCS3 with real and purpose-built test themes running in the XMB:

- **Lighting uniforms.** `_Material` = tint (the actor's colour) plus fixed columns (1, 0.7, 40, 0) / (0, 6, 0, 0) /
  (0.12, 3, 0, 0). `_LightingMisc` = ambient (sum of type-2 lights), the main light's colour *unscaled*, brightness 1.
  `_SpotLight` = position, attenuation, position + direction, white specular. `_UVTransform` = (offset.xy, scale.xy),
  applied as `uv * scale + offset`.
- **Texture types.** A texture's `type` is the slot it fills: 0 ColorMap, 1 NormalMap, 2 SpecularMap, 3 a second
  NormalMap (replaces type 1), 4 ReflectionMap, 5 DiffuseWarp. A material uses at most 4 textures. Empty slots get the
  firmware's defaults: a 32×32 white texture (colour and specular) and a 64×16 ramp = floor(x·255/63) (DiffuseWarp).
- **Program choice.** An effect named `pure_texture` uses variant `0000`, one named `sce01` uses `sce01.fpo`; any other
  (`basic_lighting`) picks the variant from the filled slots: +1 NormalMap, type 3 → 3, +4 ReflectionMap, +8 lighting
  (always on). The variant name is its bits 1, 2, 4, 8 as `1`/`0`.
- **Effect state.** The name is searched (lower case) for: `alpha_0` (no blending, no alpha test), `alpha_1` (default),
  `alpha_add` (ONE/ONE blending), `depth_0` (no depth test or write), `depth_1` (default). Defaults: depth test LEQUAL
  with writes, alpha test GREATER 0, blending SRC_ALPHA/ONE_MINUS_SRC_ALPHA. `edge_lit` is read by the firmware but
  never used when drawing. Back faces are culled (front = CCW).
- **Draw order.** Actors without `zsort` first, in file order; then `front_to_back` ones (nearest first); then
  `back_to_front` ones (farthest first). Depth is taken along the camera direction; equal depths keep file order.
- **Transforms.** Actor matrix = translation · Rz · Ry · Rx · scale (X applied first).
- **Camera.** `type` 0 is a perspective camera (`yfov` = vertical angle); `type` 1 is orthographic, with `ymag` = the
  full height of the view. Both are 16:9, with `znear`/`zfar` mapped to −1…1.
- **Textures.** The GTF's own mip levels (no generated ones); always WRAP with LINEAR_MIPMAP_NEAREST / LINEAR. The
  theme's `wrap_*` and `*_filter` attributes are ignored by the firmware. Swizzled (Z-order) textures, the pitch of
  linear ones and the component remap are decoded. The firmware only accepts B8, A8R8G8B8 and DXT1/3/5 GTF textures;
  any other format (the 16-bit ones included) stops the theme from loading, so the tool refuses it too.
- **Texture memory.** The firmware reserves 15 MiB for a theme's textures. A theme that needs more does not load on
  the console, and the tool says so.
- **JPEG textures (`ext 0`).** Decoded as the firmware's `cellJpgDec` does it on the PPU, byte for byte: Sony's AltiVec
  IDCT, chroma replicated (no smoothing) and an AltiVec YCbCr → RGB, alpha 255. Baseline and progressive, any chroma
  subsampling, greyscale and restart markers were each checked against the firmware. A square power-of-two image gets
  the firmware's own mip chain (2×2 averages); any other size gets one level. The firmware has no other decoder for
  these textures, so anything that is not a JPEG is refused.
- **Script API.** The whole set the firmware gives theme scripts: `Actor` / `Camera` / `Light` setters (with timed
  linear or Bézier interpolation), animation weight/speed/time and `getAnimIndex`, `IntervalTimer`, `OneShotTimer`,
  `Date`, `System`, and the firmware's additions to `Math` (`dot`, `cross`, `normalize`, `lerp`, `len`, `clamp`,
  `rand01`, `rand11`) with its float32 vector rules.
- **Vertex data.** Each Edge attribute carries the RSX input it feeds; `vert0` reads position (0), normal (2), colour (3),
  UV (8) and tangent (14). A missing colour reads as (1, 1, 1, 1).

## Format sources

- Edge index decompression: algorithm from FiveFury (Hancapo/fivefury, Unlicense).
- Container, ES01 and EA03: specification from jwfeniello/dynamicthemer (`docs/formats.md`, `docs/ea03-format.md`);
  own implementation.
- VSMX: opcode table from RCOMage (`src/vsmx.c`) and semantics from dynamicthemer; own implementation.

## Tested with

- Heavy Rain™ Dynamic Theme (Alley)
- Heavy Rain™ Crime Scene dynamic theme (rain, clouds, splashes, police lights, skinned characters, specular map)
- The Last of Us™ dynamic themes (the house and the city)
- Assassin's Creed® Revelations dynamic theme (orthographic camera)

The features no real theme uses (JPEG textures, mixed `zsort` groups, rejected formats, the texture memory limit) were
checked with test themes built for the purpose, captured with the console's firmware running in RPCS3. If a theme doesn't look right,
please open an issue with the log from the window (or `--log`) and the theme's name.

## License

[MIT](LICENSE). PlayStation and PS3 are trademarks of Sony Interactive Entertainment. Heavy Rain is a trademark of its
respective owners. Wallpaper Engine is a product of Wallpaper Engine Team. This project is not affiliated with or
endorsed by any of them.
