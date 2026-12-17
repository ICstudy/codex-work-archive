@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0" || exit /b 1
where py >nul 2>&1
if not errorlevel 1 goto use_launcher
where python >nul 2>&1
if not errorlevel 1 goto use_python
echo Python 3.9+ is required. See README.md.
pause
exit /b 1
:use_launcher
py -3 -B archive.py menu
goto finish
:use_python
python -B archive.py menu
:finish
set result=%errorlevel%
pause
exit /b %result%
