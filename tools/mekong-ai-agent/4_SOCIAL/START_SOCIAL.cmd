@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PY="
if exist "python_path.txt" set /p PY=<python_path.txt
if defined PY goto run
python -c "import sys;sys.exit(sys.version_info<(3,8))" >nul 2>nul && set "PY=python"
if defined PY goto run
py -3 -c "import sys;sys.exit(sys.version_info<(3,8))" >nul 2>nul && set "PY=py"
if defined PY goto run
echo.
echo Python was not found on this computer.
echo Put the full path of python.exe from Mekong Video Studio (tools folder)
echo into a new file here named python_path.txt, then open this file again.
echo.
pause
exit /b 1
:run
"%PY%" social.py
if errorlevel 1 pause
