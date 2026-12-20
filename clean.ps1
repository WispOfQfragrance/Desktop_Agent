<#
.SYNOPSIS
    清理 Desktop_Agent 的打包产物与运行时文件。

.DESCRIPTION
    清理内容:
      1. 打包产物: dist / build / release 目录、项目根目录下的 zip 包
      2. 运行时数据: backend\data 下的对话记录、长期记忆、待评审记录、
         自定义人设、浏览器登录态、临时文件
      3. Python 缓存: __pycache__、*.pyc、*.pyo
      4. 日志: *.log
      5. 项目根目录和 backend 目录下的临时文件( tmp*、8 位随机名文件、NVIDIA Corporation )

    不会清理:
      源码、README、start_agent.ps1 / clean.ps1 / package.ps1、docs、
      .venv、.git、Live2D 模型目录、backend\models 中的模型文件。

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\clean.ps1
    powershell -ExecutionPolicy Bypass -File .\clean.ps1 -DryRun
    powershell -ExecutionPolicy Bypass -File .\clean.ps1 -Force
#>
[CmdletBinding()]
param(
    [switch]$Force,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$script:totalBytes = [long]0

function Format-Size {
    param([long]$Bytes)
    if ($Bytes -ge 1GB) { return "{0:N2} GB" -f ($Bytes / 1GB) }
    if ($Bytes -ge 1MB) { return "{0:N2} MB" -f ($Bytes / 1MB) }
    if ($Bytes -ge 1KB) { return "{0:N2} KB" -f ($Bytes / 1KB) }
    return "$Bytes B"
}

function Remove-Entry {
    param(
        [string]$Path,
        [string]$Label
    )
    if (-not (Test-Path -LiteralPath $Path)) { return }
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if ($null -eq $item) { return }
    $bytes = [long]0
    if ($item.PSIsContainer) {
        $sum = (Get-ChildItem -LiteralPath $Path -Recurse -Force -File -ErrorAction SilentlyContinue |
            Measure-Object -Property Length -Sum).Sum
        if ($null -ne $sum) { $bytes = [long]$sum }
    } else {
        $bytes = [long]$item.Length
    }
    $script:totalBytes += $bytes
    $tag = if ($DryRun) { "DRY-RUN" } else { "DELETE " }
    Write-Host ("  [{0}] {1} ({2})" -f $tag, $Label, (Format-Size $bytes))
    if (-not $DryRun) {
        try {
            Remove-Item -LiteralPath $Path -Recurse -Force -ErrorAction Stop
        } catch {
            Write-Warning ("删除失败: {0} -> {1}" -f $Path, $_.Exception.Message)
        }
    }
}

Write-Host "=== Desktop_Agent 清理脚本 ===" -ForegroundColor Cyan
Write-Host ("项目目录: {0}" -f $root)

# ---------- 0. 检查是否有本应用进程在运行 ----------
$running = @(Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" -ErrorAction SilentlyContinue |
    Where-Object {
        $_.CommandLine -and
        $_.CommandLine -like "*Desktop_Agent*" -and
        ($_.CommandLine -match "run_app\.py|backend[\\/]main\.py")
    })
if ($running.Count -gt 0) {
    Write-Host ""
    Write-Host ("检测到 Desktop_Agent 正在运行 (PID: {0})" -f (($running | ForEach-Object { $_.ProcessId }) -join ", ")) -ForegroundColor Yellow
    if (-not $DryRun) {
        $doStop = $Force
        if (-not $Force) {
            $ans = Read-Host "是否先结束这些进程再清理? [y/N]"
            $doStop = ($ans -match '^(y|yes)$')
        }
        if ($doStop) {
            foreach ($p in $running) {
                try {
                    Stop-Process -Id $p.ProcessId -Force -ErrorAction Stop
                    Write-Host ("  已结束进程 PID {0}" -f $p.ProcessId)
                } catch {
                    Write-Warning ("结束进程失败 PID {0}: {1}" -f $p.ProcessId, $_.Exception.Message)
                }
            }
            Start-Sleep -Milliseconds 500
        } else {
            Write-Warning "应用仍在运行，backend\data 中的数据库/浏览器登录态可能无法删除，请手动关闭后再试。"
        }
    }
}

# ---------- 1. 打包产物 ----------
Write-Host ""
Write-Host "[1/5] 打包产物" -ForegroundColor Green
foreach ($dirName in @("dist", "build", "release")) {
    Remove-Entry (Join-Path $root $dirName) $dirName
}
Get-ChildItem -LiteralPath $root -Force -File -ErrorAction SilentlyContinue |
    Where-Object { $_.Extension -in @(".zip", ".7z", ".rar") } |
    ForEach-Object { Remove-Entry $_.FullName $_.Name }

# ---------- 2. 运行时数据 ----------
Write-Host ""
Write-Host "[2/5] 运行时数据 (对话记忆 / 评审记录 / 自定义人设 / 浏览器登录态)" -ForegroundColor Green
$dataDir = Join-Path $root "backend\data"
if (Test-Path -LiteralPath $dataDir) {
    $children = @(Get-ChildItem -LiteralPath $dataDir -Force -ErrorAction SilentlyContinue)
    if ($children.Count -eq 0) {
        Write-Host "  (已是空的)"
    }
    foreach ($child in $children) {
        $label = "backend\data\" + $child.Name
        Remove-Entry $child.FullName $label
    }
} else {
    Write-Host "  (backend\data 不存在)"
}

# ---------- 3. Python 缓存 ----------
Write-Host ""
Write-Host "[3/5] Python 缓存" -ForegroundColor Green
foreach ($sub in @("backend", "frontend")) {
    $base = Join-Path $root $sub
    if (-not (Test-Path -LiteralPath $base)) { continue }
    Get-ChildItem -LiteralPath $base -Recurse -Force -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
        ForEach-Object {
            $rel = $_.FullName.Substring($root.Length + 1)
            Remove-Entry $_.FullName $rel
        }
    Get-ChildItem -LiteralPath $base -Recurse -Force -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Extension -in @(".pyc", ".pyo") -and $_.FullName -notlike "*\__pycache__\*" } |
        ForEach-Object {
            $rel = $_.FullName.Substring($root.Length + 1)
            Remove-Entry $_.FullName $rel
        }
}

# ---------- 4. 日志 ----------
Write-Host ""
Write-Host "[4/5] 日志" -ForegroundColor Green
foreach ($sub in @("", "backend", "frontend")) {
    $base = if ($sub) { Join-Path $root $sub } else { $root }
    if (-not (Test-Path -LiteralPath $base)) { continue }
    Get-ChildItem -LiteralPath $base -Recurse -Force -File -Filter "*.log" -ErrorAction SilentlyContinue |
        Where-Object {
            $_.FullName -notlike "*\.venv\*" -and
            $_.FullName -notlike "*\.git\*" -and
            $_.FullName -notlike "*\backend\data\*"
        } |
        ForEach-Object {
            $rel = $_.FullName.Substring($root.Length + 1)
            Remove-Entry $_.FullName $rel
        }
}

# ---------- 5. 临时文件 ----------
Write-Host ""
Write-Host "[5/5] 临时文件" -ForegroundColor Green
# 根目录 + backend 顶层的临时文件/目录
$scanDirs = @($root, (Join-Path $root "backend"))
foreach ($dir in $scanDirs) {
    if (-not (Test-Path -LiteralPath $dir)) { continue }
    foreach ($item in @(Get-ChildItem -LiteralPath $dir -Force -ErrorAction SilentlyContinue)) {
        $isTemp = $false
        if ($item.Name -like "tmp*") { $isTemp = $true }
        elseif ($item.Name -eq "NVIDIA Corporation") { $isTemp = $true }
        elseif (-not $item.PSIsContainer -and $item.Name -match '^[a-z0-9]{8}$') { $isTemp = $true }
        if ($isTemp) {
            $rel = $item.FullName.Substring($root.Length + 1)
            Remove-Entry $item.FullName $rel
        }
    }
}

# ---------- 汇总 ----------
Write-Host ""
Write-Host ("清理完成，共 {0}: {1}" -f $(if ($DryRun) { "可清理(演练)" } else { "释放/清理" }), (Format-Size $script:totalBytes)) -ForegroundColor Cyan
if ($DryRun) {
    Write-Host "这是 -DryRun 演练模式，未删除任何文件。"
}
Write-Host "提示: 清理后再次启动应用，会重新创建 backend\data 并使用默认角色设定。"
