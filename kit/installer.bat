@echo off
rem Telecharge Python et les moteurs dans le dossier "moteurs". Rien n'est installe dans Windows.
set "PY=%~dp0moteurs\python\tools\python.exe"
if exist "%~dp0moteurs\pret-2.txt" exit /b 0
echo Telechargement des moteurs (une seule fois, environ 170 Mo).
if exist "%PY%" goto paquets
if not exist "%~dp0moteurs\python" mkdir "%~dp0moteurs\python"
curl.exe -L --fail --retry 3 -o "%~dp0moteurs\python.zip" https://api.nuget.org/v3-flatcontainer/python/3.12.10/python.3.12.10.nupkg || goto rate
tar.exe -xf "%~dp0moteurs\python.zip" -C "%~dp0moteurs\python" || goto rate
del "%~dp0moteurs\python.zip"
:paquets
"%PY%" -m ensurepip --default-pip >nul || goto rate
"%PY%" -m pip install --no-warn-script-location --only-binary=:all: -r "%~dp0app\requirements.txt" || goto rate
echo ok > "%~dp0moteurs\pret-2.txt"
exit /b 0
:rate
echo.
echo Le telechargement a echoue. Verifie la connexion internet puis relance.
echo Si ca recommence, copie ce qui est affiche au-dessus et envoie-le.
exit /b 1
