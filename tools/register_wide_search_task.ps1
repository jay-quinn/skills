# Current-user task. Never register or overwrite an unrelated task.
[CmdletBinding()]
param(
    [string]$Repo,
    [string]$Target = (Join-Path $env:USERPROFILE '.codex\skills'),
    [string]$LogPath = (Join-Path $env:LOCALAPPDATA 'YijiaQian-skills\sync.log'),
    [ValidatePattern('^([01]\d|2[0-3]):[0-5]\d$')][string]$At = '03:30',
    [switch]$Preview
)
$ErrorActionPreference = 'Stop'
if (-not $Repo) { $Repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path }
$Repo = (Resolve-Path -LiteralPath $Repo).Path
$python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
$time = [datetime]::ParseExact($At, 'HH:mm', [Globalization.CultureInfo]::InvariantCulture)
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$task = 'CodexWideSearchSkillSync'
$dir = Join-Path $env:LOCALAPPDATA 'YijiaQian-skills\runner'
$runner = Join-Path $dir 'sync_skills.py'
$argument = '-B -X utf8 "{0}" --repo "{1}" --target "{2}" --log "{3}"' -f $runner,$Repo,([IO.Path]::GetFullPath($Target)),([IO.Path]::GetFullPath($LogPath))
$action = New-ScheduledTaskAction -Execute $python -Argument $argument -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -Daily -At $time
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 15)
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
if ($Preview) { $action; $trigger; return }
if (Get-ScheduledTask -TaskName $task -TaskPath '\' -ErrorAction SilentlyContinue) { throw 'Task already exists. Inspect it before changing it.' }
New-Item -ItemType Directory -Path $dir -Force | Out-Null
foreach ($file in 'sync_skills.py','validate_skill.py') {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination $dir
}
Register-ScheduledTask -TaskName $task -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description 'Fast-forward skills catalog and update wide-search only.' -ErrorAction Stop | Select-Object TaskName,State
