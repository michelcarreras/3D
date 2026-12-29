@echo off
title Essai 3D
call "%~dp0installer.bat"
if errorlevel 1 goto rate
rem La fenetre s'ouvre et cette console se ferme.
start "" "%~dp0moteurs\python\tools\pythonw.exe" "%~dp0app\interface\fenetre.py" %*
exit /b 0
:rate
echo.
pause
exit /b 1
