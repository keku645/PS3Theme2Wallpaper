# Builds release\PS3toWallpaperEngine.exe with PyInstaller in an isolated virtual environment (.venv_build).
# Usage: powershell -ExecutionPolicy Bypass -File tools\build_exe.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$venv = Join-Path $root ".venv_build"
if (-not (Test-Path (Join-Path $venv "Scripts\python.exe"))) {
    python -m venv $venv
    & (Join-Path $venv "Scripts\python.exe") -m pip install --quiet --disable-pip-version-check pyinstaller pillow
}
$work = Join-Path $env:TEMP "ps3theme2wallpaper_build"
& (Join-Path $venv "Scripts\pyinstaller.exe") --noconfirm --clean --onefile --windowed `
    --name PS3toWallpaperEngine --icon (Join-Path $root "icon.ico") `
    --add-data "$(Join-Path $root 'runtime');runtime" --add-data "$(Join-Path $root 'icon.ico');." `
    --paths $root --distpath (Join-Path $root "release") --workpath $work --specpath $work `
    (Join-Path $root "app.py")
Write-Host "Done: $(Join-Path $root 'release\PS3toWallpaperEngine.exe')"
