@setlocal
@rem After an update the newer version is used here, too. The starter knows which one that is.
@rem findstr itself cannot open a folder with Hindi letters, so the file is handed to it.
@if exist "%~dp0app\launch.pyw" findstr /c:"--terminal" <"%~dp0app\launch.pyw" >nul 2>&1 && goto chosen
@set "PYTHONPATH=%~dp0src"
@"%~dp0.venv\Scripts\python.exe" -m sam %*
@exit /b %errorlevel%
:chosen
@"%~dp0.venv\Scripts\python.exe" "%~dp0app\launch.pyw" --terminal %*
