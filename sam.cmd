@setlocal
@set "PYTHONPATH=%~dp0src"
@"%~dp0.venv\Scripts\python.exe" -m sam %*
