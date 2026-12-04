@echo off
rem Builds a standalone Windows app:  dist\ClipForge\ClipForge.exe  (+ ClipForge-win64.zip)
setlocal
cd /d "%~dp0"
where python >nul 2>nul || (
  echo Python 3.10 or newer is required. Get it from https://www.python.org/downloads/
  pause & exit /b 1
)
if not exist .venv\Scripts\python.exe python -m venv .venv
set PY=.venv\Scripts\python.exe
%PY% -m pip install --upgrade pip
%PY% -m pip install -r requirements.txt pyinstaller || (pause & exit /b 1)

if not exist assets\models\modnet.onnx (
  mkdir assets\models 2>nul
  curl --fail --location --retry 2 -o assets\models\modnet.onnx.tmp https://huggingface.co/Xenova/modnet/resolve/main/onnx/model.onnx || (del /q assets\models\modnet.onnx.tmp 2>nul & exit /b 1)
  move /y assets\models\modnet.onnx.tmp assets\models\modnet.onnx >nul || exit /b 1
)
%PY% -m PyInstaller --noconfirm --clean --windowed --name ClipForge --collect-all faster_whisper --collect-all ctranslate2 --collect-all onnxruntime --collect-data tokenizers --exclude-module hf_xet --icon assets\clipforge.ico --add-data "assets;assets" clipforge.py || (pause & exit /b 1)

rem Put ffmpeg.exe next to ClipForge.exe (self-contained) and drop the Qt parts the app never uses
powershell -NoProfile -ExecutionPolicy Bypass -File .github\slim.ps1 -App dist\ClipForge || (pause & exit /b 1)

powershell -NoProfile -Command "Compress-Archive -Force -Path 'dist\ClipForge' -DestinationPath 'ClipForge-win64.zip'"
echo.
echo Done!  Run dist\ClipForge\ClipForge.exe   (or share ClipForge-win64.zip)
pause
