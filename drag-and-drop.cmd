@echo off
rem ============================================================
rem  Drag PNG / JPG / EXE / shortcut files onto this .cmd
rem  Output: same folder, <name>_rounded.png (256px, full-bleed, transparent rounded corners)
rem  To change radius, edit RADIUS below (0.2 / 0.225 / 0.25)
rem ============================================================
setlocal
set "RADIUS=0.225"
set "SCRIPT=%~dp0make-iconpack-fullbleed.ps1"

if "%~1"=="" (
  echo.
  echo   Drag image or program files onto this file.
  echo   Or run: make-iconpack-fullbleed.ps1 "path\logo.png" -OutDir out
  echo.
  pause
  exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT%" -Radius %RADIUS% %*
echo.
pause
