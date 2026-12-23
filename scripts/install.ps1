# Installs League Draft Assistant for the current user. No administrator rights needed.
param(
    [string]$Target = "$env:LOCALAPPDATA\Programs\League Draft Assistant",
    [string]$Data = "$env:LOCALAPPDATA\League Draft Assistant",
    [string]$Shortcuts = [Environment]::GetFolderPath('Programs'),
    [switch]$Uninstall
)
$ErrorActionPreference = 'Stop'
$name = 'League Draft Assistant'
$link = Join-Path $Shortcuts "$name.lnk"
$exe = Join-Path $Target "$name.exe"

if (Get-Process -Name $name -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe }) { throw "Close $name first." }
if ($Uninstall) {
    if (Test-Path $link) { Remove-Item $link }
    if (Test-Path $exe) { Remove-Item $Target -Recurse -Force }
    "Removed. Your data is still in $Data"
    return
}

$source = Join-Path $PSScriptRoot $name
if (-not (Test-Path (Join-Path $source "$name.exe"))) { throw 'Run scripts\build_app.py first.' }
if (Test-Path $exe) { Remove-Item $Target -Recurse -Force }
New-Item -ItemType Directory -Force $Target, $Data | Out-Null
Copy-Item (Join-Path $source '*') $Target -Recurse -Force

# First install from the project folder: bring existing drafts, pool, matches and key along.
$project = Split-Path $PSScriptRoot
if (-not (Test-Path (Join-Path $Data 'league_draft_assistant.db'))) {
    Get-ChildItem (Join-Path $project 'data') -Filter '*.db*' -File -ErrorAction SilentlyContinue | Copy-Item -Destination $Data
    if (Test-Path (Join-Path $project '.env')) { Copy-Item (Join-Path $project '.env') $Data }
}

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($link)
$shortcut.TargetPath = $exe
$shortcut.WorkingDirectory = $Target
$shortcut.Save()
"Installed. Find $name in the Start menu."
