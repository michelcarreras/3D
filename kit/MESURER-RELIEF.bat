@echo off
title Essai 3D - relief
call "%~dp0installer.bat"
if errorlevel 1 goto fin
set PYTHONUTF8=1
"%~dp0moteurs\python\tools\python.exe" "%~dp0app\principal.py" --relief
:fin
echo.
pause
