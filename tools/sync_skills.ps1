[CmdletBinding()]
param(
    [string]$Repo,
    [string]$Target = (Join-Path $env:USERPROFILE '.codex\skills'),
    [string]$LogPath = (Join-Path $env:LOCALAPPDATA 'YijiaQian-skills\sync.log')
)
$ErrorActionPreference = 'Stop'
if (-not $Repo) { $Repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path }
& python.exe -B -X utf8 (Join-Path $PSScriptRoot 'sync_skills.py') --repo $Repo --target $Target --log $LogPath
exit $LASTEXITCODE
