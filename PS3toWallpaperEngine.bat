@echo off
rem Opens the PS3 dynamic theme to Wallpaper Engine converter window
cd /d "%~dp0"
where pythonw >nul 2>nul
if %errorlevel%==0 (
  start "" pythonw "%~dp0app.py"
) else (
  python "%~dp0app.py"
  if errorlevel 1 pause
)
