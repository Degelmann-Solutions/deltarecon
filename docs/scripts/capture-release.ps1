# Records every program output the documentation shows, from the Windows package
# of a release: the guided demo in both languages, and the page "Your own
# calculations on the reference model" with capture-own-calculations.ps1.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File docs\scripts\capture-release.ps1 -Archive <.zip> -Target <folder>
#
# The target folder must not exist. It gets the files this platform has in
# src\captures\v<version>\, in UTF-8 with LF line ends. The commands of the own
# calculations are read from the present captures. Run it on a Windows in
# English: the last line of the demo is the one of `pause`, which Windows writes
# in its own language and code page.
param(
  [Parameter(Mandatory = $true)][string]$Archive,
  [Parameter(Mandatory = $true)][string]$Target
)
$ErrorActionPreference = 'Stop'
$releaseArchive = (Resolve-Path -LiteralPath $Archive).Path
$releaseCommands = (Resolve-Path (Join-Path $PSScriptRoot '..\src\captures\v*\own-calculations')).Path
if (Test-Path -LiteralPath $Target) { throw "the target folder $Target exists already" }
$releaseTarget = (New-Item -ItemType Directory -Path $Target).FullName
$releaseWork = Join-Path ([IO.Path]::GetTempPath()) ([IO.Path]::GetRandomFileName())
Add-Type -AssemblyName System.IO.Compression.FileSystem
[IO.Compression.ZipFile]::ExtractToDirectory($releaseArchive, $releaseWork)
Set-Location -LiteralPath (Get-ChildItem -LiteralPath $releaseWork -Directory).FullName

function Save-Demo([string]$Language) {
  $written = Join-Path $releaseWork "demo-$Language.txt"
  cmd /d /c "quickstart.cmd --lang $Language --no-pause < NUL > `"$written`""
  if ($LASTEXITCODE -ne 0) { throw "the demo in the language $Language ended with exit status $LASTEXITCODE" }
  # Into a file the demo writes code page 1252 and CRLF.
  $text = [IO.File]::ReadAllText($written, [Text.Encoding]::GetEncoding(1252)).Replace("`r`n", "`n")
  [IO.File]::WriteAllText((Join-Path $releaseTarget "windows-$Language.txt"), $text, (New-Object Text.UTF8Encoding($false)))
}

# The own calculations read the one demo folder there is, so the second language runs after them.
Save-Demo 'en'
powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'capture-own-calculations.ps1') `
  -Source $releaseCommands -Target (Join-Path $releaseTarget 'own-calculations')
if ($LASTEXITCODE -ne 0) { throw "capture-own-calculations.ps1 ended with exit status $LASTEXITCODE" }
Save-Demo 'de'
Set-Location -LiteralPath $releaseTarget
Remove-Item -LiteralPath $releaseWork -Recurse -Force
