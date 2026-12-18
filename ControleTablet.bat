@echo off
rem Abre o programa de controle do tablet, sem janela de terminal.
setlocal
set "PROGRAMA=%~dp0controle\controle.py"
set "PYTHONW=pythonw.exe"
where pythonw.exe >nul 2>nul || set "PYTHONW=%LOCALAPPDATA%\Programs\Python\Python312\pythonw.exe"
if not "%PYTHONW%"=="pythonw.exe" if not exist "%PYTHONW%" (
  echo Python nao encontrado neste PC.
  pause
  exit /b 1
)
if not exist "%PROGRAMA%" (
  echo Programa nao encontrado: %PROGRAMA%
  pause
  exit /b 1
)
start "" "%PYTHONW%" "%PROGRAMA%"
