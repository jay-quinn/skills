<#
.SYNOPSIS
从本地 skills 仓库快进更新 main，并把指定 skill 分支安装到 Codex 技能目录。

.DESCRIPTION
脚本只允许干净工作树上的 fetch 和 fast-forward pull。它不会自动 merge、commit、push 或删除用户目录。
远程 skill 分支以 zip 临时导出，再原子地替换目标目录。替换前会保存一个带时间戳的备份。
#>
[CmdletBinding()]
param(
    [string]$Repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path,
    [string]$Remote = 'origin',
    [string]$MainBranch = 'main',
    [string]$SkillBranch = 'skill/wide-search',
    [string]$SkillName = 'wide-search',
    [string]$Target = (Join-Path $env:USERPROFILE '.codex\skills'),
    [string]$LogPath = (Join-Path $env:LOCALAPPDATA 'YijiaQian-skills\sync.log'),
    [switch]$NoPull
)

$ErrorActionPreference = 'Stop'
$Repo = (Resolve-Path -LiteralPath $Repo).Path
$Target = [IO.Path]::GetFullPath($Target)
$LogPath = [IO.Path]::GetFullPath($LogPath)

function Write-Event {
    param([string]$Action, [string]$Status, [string]$Message)
    $record = [ordered]@{
        timestamp = (Get-Date).ToUniversalTime().ToString('o')
        action = $Action
        status = $Status
        message = $Message
        repo = $Repo
        skill = $SkillName
        target = $Target
    }
    $line = $record | ConvertTo-Json -Compress
    $logDir = Split-Path -Parent $LogPath
    New-Item -ItemType Directory -Force -Path $logDir | Out-Null
    Add-Content -LiteralPath $LogPath -Value $line -Encoding UTF8
    Write-Output $line
}

function Invoke-Git {
    param([Parameter(Mandatory = $true)][string[]]$Arguments)
    $output = @(& git -C $Repo @Arguments 2>&1)
    if ($LASTEXITCODE -ne 0) {
        $detail = ($output -join [Environment]::NewLine).Trim()
        throw "git $($Arguments -join ' ') 失败。$detail"
    }
    return $output
}

function Get-DirectoryDigest {
    param([Parameter(Mandatory = $true)][string]$Path)
    if (-not (Test-Path -LiteralPath $Path -PathType Container)) { return $null }
    $lines = @(
        Get-ChildItem -LiteralPath $Path -File -Recurse | Sort-Object FullName | ForEach-Object {
            $relative = $_.FullName.Substring($Path.Length).TrimStart('\', '/')
            $hash = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash
            "$relative`t$hash"
        }
    )
    $text = [string]::Join("`n", $lines)
    $bytes = [Text.Encoding]::UTF8.GetBytes($text)
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($sha.ComputeHash($bytes))).Replace('-', '').ToLowerInvariant() }
    finally { $sha.Dispose() }
}

$stagingRoot = Join-Path ([IO.Path]::GetTempPath()) ('wide-search-sync-' + [guid]::NewGuid().ToString('N'))
$archive = Join-Path ([IO.Path]::GetTempPath()) ('wide-search-sync-' + [guid]::NewGuid().ToString('N') + '.zip')
$destination = Join-Path $Target $SkillName

try {
    if (-not (Test-Path -LiteralPath (Join-Path $Repo '.git'))) { throw "不是 Git 仓库：$Repo" }
    $status = @(Invoke-Git @('status', '--porcelain'))
    if ($status.Count -gt 0) {
        throw "工作树有未提交改动。为保护本地内容，脚本没有 pull 或安装。"
    }
    $branch = ((Invoke-Git @('branch', '--show-current')) -join '').Trim()
    if ($branch -ne $MainBranch) {
        throw "当前分支是 $branch，需要在 $MainBranch 上运行同步。"
    }

    Invoke-Git @('fetch', '--prune', $Remote, $MainBranch, $SkillBranch) | Out-Null
    if (-not $NoPull) {
        Invoke-Git @('pull', '--ff-only', $Remote, $MainBranch) | Out-Null
    }
    $skillMarker = ((Invoke-Git @('cat-file', '-e', "${Remote}/${SkillBranch}:SKILL.md")) -join '').Trim()
    if ($LASTEXITCODE -ne 0) { throw "远程缺少 ${SkillBranch}:SKILL.md" }

    New-Item -ItemType Directory -Force -Path $stagingRoot | Out-Null
    Invoke-Git @('archive', '--format=zip', "--output=$archive", "${Remote}/${SkillBranch}") | Out-Null
    Expand-Archive -LiteralPath $archive -DestinationPath $stagingRoot -Force
    $stagedSkill = Join-Path $stagingRoot 'SKILL.md'
    if (-not (Test-Path -LiteralPath $stagedSkill -PathType Leaf)) {
        throw "${SkillBranch} 导出的内容缺少 SKILL.md"
    }

    $sourceDigest = Get-DirectoryDigest $stagingRoot
    $targetDigest = Get-DirectoryDigest $destination
    if ($sourceDigest -eq $targetDigest -and $null -ne $targetDigest) {
        Write-Event 'sync' 'unchanged' '远程 skill 与本地安装目录一致，没有替换文件。'
        exit 0
    }

    New-Item -ItemType Directory -Force -Path $Target | Out-Null
    $backup = $null
    if (Test-Path -LiteralPath $destination) {
        $backup = "$destination.bak-$(Get-Date -Format 'yyyyMMddHHmmss')"
        Move-Item -LiteralPath $destination -Destination $backup
    }
    Move-Item -LiteralPath $stagingRoot -Destination $destination
    $message = if ($backup) { "已安装新版本，旧目录备份为 $backup。" } else { '已安装新版本。' }
    Write-Event 'sync' 'updated' $message
}
catch {
    try { Write-Event 'sync' 'failed' $_.Exception.Message } catch { }
    exit 1
}
finally {
    if (Test-Path -LiteralPath $stagingRoot) { Remove-Item -LiteralPath $stagingRoot -Recurse -Force }
    if (Test-Path -LiteralPath $archive) { Remove-Item -LiteralPath $archive -Force }
}
