<#
.SYNOPSIS
注册当前用户每天执行 wide-search 同步的 Windows 计划任务。
#>
[CmdletBinding()]
param(
    [string]$Repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path,
    [string]$Target = (Join-Path $env:USERPROFILE '.codex\skills'),
    [string]$LogPath = (Join-Path $env:LOCALAPPDATA 'YijiaQian-skills\sync.log'),
    [string]$TaskName = 'CodexWideSearchSkillSync',
    [ValidatePattern('^([01]\d|2[0-3]):[0-5]\d$')]
    [string]$At = '03:30'
)

$ErrorActionPreference = 'Stop'
$Repo = (Resolve-Path -LiteralPath $Repo).Path
$syncScript = (Resolve-Path -LiteralPath (Join-Path $Repo 'tools\sync_skills.ps1')).Path
$time = [datetime]::ParseExact($At, 'HH:mm', [Globalization.CultureInfo]::InvariantCulture)
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$argument = "-NoProfile -ExecutionPolicy Bypass -File `"$syncScript`" -Repo `"$Repo`" -Target `"$Target`" -LogPath `"$LogPath`""

$action = New-ScheduledTaskAction -Execute 'PowerShell.exe' -Argument $argument -WorkingDirectory $Repo
$trigger = New-ScheduledTaskTrigger -Daily -At $time
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType InteractiveToken -RunLevel Limited
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
$task = Get-ScheduledTask -TaskName $TaskName
Write-Output ([ordered]@{
    task_name = $task.TaskName
    state = $task.State.ToString()
    user = $user
    schedule = "daily $At (local time)"
    action = $argument
} | ConvertTo-Json -Compress)
