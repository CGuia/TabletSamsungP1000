# Cria o atalho que abre o painel, sem janela, quando você entra no Windows.
# Para desfazer: apague "Painel do PC" da pasta Inicializar (Win+R, shell:startup).
$ErrorActionPreference = 'Stop'
$atalho = Join-Path ([Environment]::GetFolderPath('Startup')) 'Painel do PC.lnk'
$pythonw = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\pythonw.exe'
$painel = Join-Path $PSScriptRoot 'iniciar.pyw'
if (-not (Test-Path $pythonw)) { throw "pythonw não encontrado em $pythonw" }

$a = (New-Object -ComObject WScript.Shell).CreateShortcut($atalho)
$a.TargetPath = $pythonw
$a.Arguments = "`"$painel`""
$a.WorkingDirectory = $PSScriptRoot
$a.Description = 'Painel do PC para o tablet (porta 8765)'
$a.Save()
Get-Item $atalho | Select-Object FullName, Length | Format-List
