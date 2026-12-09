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
| GTF textures (DXT1/3/5, ARGB8, swizzled and linear) and GIM images | `ps3theme/images.py` |
| PLAYSTATION Edge geometry (compressed indices, vertex streams, skinning) | `ps3theme/edge.py` |
| ES01 skeletons and Edge EA03 animation | `ps3theme/anim.py` |
| VSMX script (parser and disassembler) | `ps3theme/vsmx.py` |
| RSX fragment program → GLSL translator | `ps3theme/rsxfp.py` |
| Firmware detection, Wallpaper Engine detection, preview, install | `ps3theme/install.py` |
| Browser runtime: script VM + WebGL2 renderer | `runtime/raf.js`, `runtime/raf_gl.js`, `runtime/index.html` |

### Shaders and lighting come from the firmware

The tool reads `vsh/resource/qgl/raf.qrc` from the firmware's `dev_flash`, extracts the RAF engine's fragment programs
(`_gen_ubber1_XXXX.fpo`), and `ps3theme/rsxfp.py` translates their RSX microcode to GLSL instruction by instruction.
The vertex program is a port of `vert0.vpo`.

Nothing in the lighting was tuned by eye. These values were measured in an RSX capture from RPCS3 with a real theme
running in the XMB:
- `_Material` = tint (the actor's colour) plus fixed columns (1, 0.7, 40, 0) / (0, 6, 0, 0) / (0.12, 3, 0, 0).
- `_LightingMisc` = ambient (sum of type-2 lights), the main light's colour *unscaled*, brightness 1.
- `_SpotLight` = position, attenuation, position + direction, white specular.
- `_UVTransform` = (offset.xy, scale.xy), applied as `uv * scale + offset`.
- Default textures: a 64×16 `DiffuseWarp` ramp = floor(x·255/63), and a 32×32 white specular map.
- Blending SRC_ALPHA / ONE_MINUS_SRC_ALPHA; `depth_0` = no depth test or write; back faces culled (front = CCW).

## Format sources

- Edge index decompression: algorithm from FiveFury (Hancapo/fivefury, Unlicense).
- Container, ES01 and EA03: specification from jwfeniello/dynamicthemer (`docs/formats.md`, `docs/ea03-format.md`);
  own implementation.
- VSMX: opcode table from RCOMage (`src/vsmx.c`) and semantics from dynamicthemer; own implementation.

## Tested with

- Heavy Rain™ Dynamic Theme (Alley)
- Heavy Rain™ Crime Scene dynamic theme (rain, clouds, splashes, police lights, skinned characters)

Other themes should work as long as they only use features listed above. If one doesn't, please open an issue with the
log from the window (or `--log`) and the theme's name.

## Not yet verified against the console

- Texture types other than 0 (colour) and 1 (object-space normals). The firmware has slots for tangent-space normals,
  specular, reflection and a custom ramp, but the type→slot mapping still needs a capture. Type 2 appears in Crime Scene
  (probably specular); for now it falls back to the default white specular and the log shows a warning.
- Effects not used by Heavy Rain (`edge_lit`, `alpha_add`, `alpha_0`): blend state and edge values.
- Actor rotation order (X→Y→Z assumed) and vertex colour (Edge semantic 9).
- Swizzled (non-linear) uncompressed RSX textures: implemented, not yet tested with a real theme.

## License

[MIT](LICENSE). PlayStation and PS3 are trademarks of Sony Interactive Entertainment. Heavy Rain is a trademark of its
respective owners. Wallpaper Engine is a product of Wallpaper Engine Team. This project is not affiliated with or
endorsed by any of them.
