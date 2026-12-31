@echo off
rem Installs SAM for the current Windows user. Needs no administrator rights.
rem Everything that is downloaded is named first, and you are asked before.
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title Install SAM

".venv\Scripts\python.exe" -c "import sys, pip; sys.exit(sys.version_info[:2] != (3, 12))" >nul 2>&1
if not errorlevel 1 goto packages
py -3.12 --version >nul 2>&1
if errorlevel 1 (
    echo SAM needs Python 3.12. Please install it from https://www.python.org/downloads/
    echo and then start this file again.
    pause
    exit /b 1
)
echo Making SAM's own Python folder .venv ...
rem One that was not finished, or is for another Python, is made anew. It holds only packages.
py -3.12 -m venv --clear .venv || goto failed

:packages
".venv\Scripts\python.exe" -c "import psutil, cryptography" >nul 2>&1
if not errorlevel 1 goto voice
echo.
echo SAM needs two packages from pypi.org: psutil and cryptography (about 5 MB).
choice /c YN /m "Download them now"
if errorlevel 2 goto stopped
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check "psutil>=6.0,<8.0" "cryptography>=51.0,<52.0" || goto failed

:voice
".venv\Scripts\python.exe" -c "import faster_whisper, kokoro_onnx, sounddevice, sherpa_onnx" >nul 2>&1
if not errorlevel 1 goto app
echo.
echo For voice SAM needs more packages from pypi.org (about 300 MB, optional).
choice /c YN /m "Download them now"
if errorlevel 2 goto app
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check "sounddevice>=0.5,<0.6" "faster-whisper>=1.2,<1.3" "kokoro-onnx>=0.6,<0.7" "sherpa-onnx>=2.0.4,<2.1" && goto app
echo.
echo The voice packages could not be installed, so SAM can only write for now.
echo Start this file again later to add her voice.

:app
set "PYTHONPATH=%~dp0src"
".venv\Scripts\python.exe" -m sam app install || goto failed
echo.
echo SAM is installed. Double-click SAM on your desktop.
echo AI models are not included. README.md says how to get them.
pause
exit /b 0

:stopped
echo Nothing was downloaded, and SAM is not installed.
pause
exit /b 1

:failed
echo.
echo That did not work. The lines above say why. You can start this file again.
pause
exit /b 1
