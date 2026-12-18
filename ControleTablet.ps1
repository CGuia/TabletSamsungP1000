# Abre o programa de controle do tablet, sem janela de terminal.
$programa = Join-Path $PSScriptRoot 'controle\controle.py'
$pythonw = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (-not $pythonw) { $pythonw = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\pythonw.exe' }
if (-not (Test-Path $pythonw)) { Write-Error 'Python nao encontrado neste PC.'; exit 1 }
if (-not (Test-Path $programa)) { Write-Error "Programa nao encontrado: $programa"; exit 1 }
Start-Process -FilePath $pythonw -ArgumentList "`"$programa`"" -WorkingDirectory $PSScriptRoot
