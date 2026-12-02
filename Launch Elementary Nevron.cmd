@echo off
setlocal
cd /d "%~dp0"
set "check=import sys,struct; sys.exit(sys.version_info < (3, 10) or struct.calcsize('P') != 8)"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "%check%" >nul 2>&1
    if not errorlevel 1 goto use_venv
)
py -3 -c "%check%" >nul 2>&1
if not errorlevel 1 goto use_py
python -c "%check%" >nul 2>&1
if not errorlevel 1 goto use_python
echo Install 64-bit Python 3.10 or later, then open this launcher again.
echo See START HERE.txt for setup instructions.
pause
exit /b 1

:use_py
py -3 -B app.py %*
goto finish

:use_python
python -B app.py %*
goto finish

:use_venv
".venv\Scripts\python.exe" -B app.py %*

:finish
set "NEVRON_EXIT=%errorlevel%"
if not "%NEVRON_EXIT%"=="0" pause
exit /b %NEVRON_EXIT%
