<#
.SYNOPSIS
    打包 Desktop_Agent 为干净的发布包(zip)。

.DESCRIPTION
    生成到 dist\Desktop_Agent_<时间戳>\ 并压缩为同名 zip。
    会自动:
      - 排除 .git / .venv / backend\data(对话/记忆/登录态)/ 缓存 / 日志 / 临时文件
      - 把 backend\config.yaml 中的真实 API Key 替换为占位符 YOUR_API_KEY_HERE
      - 默认附带 Live2D 模型(原神 / 大肥鱼-B站)与 SenseVoice 离线语音模型;
        若本地缺少 SenseVoice 模型,会尝试从同级 MyAgent / Coopanion 目录复制,
        否则联网下载并校验大小与 SHA256

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\package.ps1
    powershell -ExecutionPolicy Bypass -File .\package.ps1 -Version v1.0
    powershell -ExecutionPolicy Bypass -File .\package.ps1 -SkipModels
    powershell -ExecutionPolicy Bypass -File .\package.ps1 -SkipDocs -SkipZip
#>
[CmdletBinding()]
param(
    [string]$Version = "",
    [switch]$SkipModels,
    [switch]$SkipDocs,
    [switch]$SkipZip
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

function Format-Size {
    param([long]$Bytes)
    if ($Bytes -ge 1GB) { return "{0:N2} GB" -f ($Bytes / 1GB) }
    if ($Bytes -ge 1MB) { return "{0:N2} MB" -f ($Bytes / 1MB) }
    if ($Bytes -ge 1KB) { return "{0:N2} KB" -f ($Bytes / 1KB) }
    return "$Bytes B"
}

function Copy-WithRobocopy {
    param(
        [string]$Source,
        [string]$Destination,
        [string[]]$ExcludeDirs = @(),
        [string[]]$ExcludeFiles = @()
    )
    if (-not (Test-Path -LiteralPath $Source)) { return }
    New-Item -ItemType Directory -Path $Destination -Force | Out-Null
    $roboArgs = @($Source, $Destination, "/E", "/NFL", "/NDL", "/NJH", "/NJS", "/NP", "/R:1", "/W:1")
    if ($ExcludeDirs.Count -gt 0) {
        $roboArgs += "/XD"
        $roboArgs += $ExcludeDirs
    }
    if ($ExcludeFiles.Count -gt 0) {
        $roboArgs += "/XF"
        $roboArgs += $ExcludeFiles
    }
    & robocopy.exe @roboArgs | Out-Null
    $code = $LASTEXITCODE
    if ($code -ge 8) {
        throw "robocopy 复制失败 (exit=$code): $Source -> $Destination"
    }
    $global:LASTEXITCODE = 0
}

function Download-SenseVoiceModel {
    param([string]$TargetDir)
    $files = @(
        @{ Name = "tokens.txt"; Size = 315894; Sha256 = "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc" },
        @{ Name = "model.int8.onnx"; Size = 239233841; Sha256 = "c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51" }
    )
    $sources = @(
        "https://modelscope.cn/models/pengzhendong/sherpa-onnx-sense-voice-zh-en-ja-ko-yue/resolve/master/{0}",
        "https://hf-mirror.com/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/{0}",
        "https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17/resolve/main/{0}"
    )
    New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
    [System.Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12

    foreach ($f in $files) {
        $dest = Join-Path $TargetDir $f.Name
        if ((Test-Path -LiteralPath $dest) -and ((Get-Item -LiteralPath $dest).Length -eq $f.Size)) {
            $existingHash = (Get-FileHash -LiteralPath $dest -Algorithm SHA256).Hash.ToLower()
            if ($existingHash -eq $f.Sha256) { continue }
        }
        $part = $dest + ".part"
        $ok = $false
        $lastErr = $null
        foreach ($src in $sources) {
            $url = $src -f $f.Name
            try {
                Write-Host ("  正在下载 {0} ({1}) ..." -f $f.Name, $url)
                if (Test-Path -LiteralPath $part) { Remove-Item -LiteralPath $part -Force }
                $wc = New-Object System.Net.WebClient
                $wc.Headers.Add("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) DesktopAgent/1.0")
                try {
                    $wc.DownloadFile($url, $part)
                } finally {
                    $wc.Dispose()
                }
                $fi = Get-Item -LiteralPath $part
                if ($fi.Length -ne $f.Size) {
                    throw ("文件大小不符: {0} != {1}" -f $fi.Length, $f.Size)
                }
                $hash = (Get-FileHash -LiteralPath $part -Algorithm SHA256).Hash.ToLower()
                if ($hash -ne $f.Sha256) {
                    throw ("SHA256 校验失败: {0}" -f $hash)
                }
                Move-Item -LiteralPath $part -Destination $dest -Force
                $ok = $true
                break
            } catch {
                $lastErr = $_.Exception.Message
                Write-Warning ("下载失败: {0} -> {1}" -f $url, $lastErr)
                if (Test-Path -LiteralPath $part) { Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue }
            }
        }
        if (-not $ok) {
            throw ("{0} 下载失败: {1}" -f $f.Name, $lastErr)
        }
    }
}

# ---------- 准备输出目录 ----------
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$pkgName = "Desktop_Agent_$stamp"
if ($Version) {
    $safeVersion = ($Version -replace '[^A-Za-z0-9._-]', '_')
    $pkgName = "Desktop_Agent_${safeVersion}_$stamp"
}
$distDir = Join-Path $root "dist"
$stage = Join-Path $distDir $pkgName
if (-not (Test-Path -LiteralPath $distDir)) {
    New-Item -ItemType Directory -Path $distDir -Force | Out-Null
}
if (Test-Path -LiteralPath $stage) {
    Remove-Item -LiteralPath $stage -Recurse -Force
}
New-Item -ItemType Directory -Path $stage -Force | Out-Null

Write-Host "=== Desktop_Agent 打包脚本 ===" -ForegroundColor Cyan
Write-Host ("输出目录: {0}" -f $stage)

$commonExcludeDirs = @("__pycache__", ".pytest_cache", ".mypy_cache")
$commonExcludeFiles = @("*.pyc", "*.pyo", "*.log", "*.tmp")

# ---------- 1. 根目录文件 ----------
Write-Host ""
Write-Host "[1/6] 复制根目录文件" -ForegroundColor Green
foreach ($f in @("README.md", "requirements.txt", "start_agent.ps1", "clean.ps1", "package.ps1")) {
    $src = Join-Path $root $f
    if (Test-Path -LiteralPath $src) {
        Copy-Item -LiteralPath $src -Destination (Join-Path $stage $f) -Force
        Write-Host ("  + {0}" -f $f)
    }
}

# ---------- 2. backend ----------
Write-Host ""
Write-Host "[2/6] 复制 backend (排除 data / config.yaml / 缓存)" -ForegroundColor Green
$srcBackend = Join-Path $root "backend"
$dstBackend = Join-Path $stage "backend"
$backendExcludeDirs = $commonExcludeDirs + @("data", "models")
$backendExcludeFiles = $commonExcludeFiles + @("config.yaml")
Copy-WithRobocopy -Source $srcBackend -Destination $dstBackend `
    -ExcludeDirs $backendExcludeDirs -ExcludeFiles $backendExcludeFiles

# ---------- 3. 脱敏 config.yaml ----------
Write-Host ""
Write-Host "[3/6] 生成脱敏 backend\config.yaml" -ForegroundColor Green
$srcConfig = Join-Path $srcBackend "config.yaml"
if (-not (Test-Path -LiteralPath $srcConfig)) {
    throw "找不到 backend\config.yaml，无法生成配置文件"
}
$cfgText = Get-Content -LiteralPath $srcConfig -Raw -Encoding UTF8
$cfgText = [regex]::Replace($cfgText, '(?m)^(\s*llm_api_key\s*:\s*).*$', '${1}"YOUR_API_KEY_HERE"')
$cfgText = [regex]::Replace($cfgText, '(?m)^(\s*vision_api_key\s*:\s*).*$', '${1}""')
$dstConfig = Join-Path $dstBackend "config.yaml"
[System.IO.File]::WriteAllText($dstConfig, $cfgText, (New-Object System.Text.UTF8Encoding($false)))
Write-Host "  llm_api_key 已替换为占位符 YOUR_API_KEY_HERE"

# ---------- 4. 前端 / 文档 / 资源 ----------
Write-Host ""
Write-Host "[4/6] 复制 frontend / docs / 素材" -ForegroundColor Green
Copy-WithRobocopy -Source (Join-Path $root "frontend") -Destination (Join-Path $stage "frontend") `
    -ExcludeDirs $commonExcludeDirs -ExcludeFiles $commonExcludeFiles
if (-not $SkipDocs) {
    Copy-WithRobocopy -Source (Join-Path $root "docs") -Destination (Join-Path $stage "docs") `
        -ExcludeDirs $commonExcludeDirs -ExcludeFiles $commonExcludeFiles
} else {
    Write-Host "  (已跳过 docs)"
}
Copy-WithRobocopy -Source (Join-Path $root "插图表情包") -Destination (Join-Path $stage "插图表情包") `
    -ExcludeDirs $commonExcludeDirs -ExcludeFiles $commonExcludeFiles

# ---------- 5. 模型 ----------
Write-Host ""
Write-Host "[5/6] 复制模型" -ForegroundColor Green
if ($SkipModels) {
    Write-Host "  (已跳过模型: 没有 Live2D 和 SenseVoice 模型，运行时首次语音会自动下载)"
} else {
    foreach ($modelDir in @("原神", "大肥鱼-B站")) {
        $srcModel = Join-Path $root $modelDir
        if (Test-Path -LiteralPath $srcModel) {
            Copy-WithRobocopy -Source $srcModel -Destination (Join-Path $stage $modelDir)
            Write-Host ("  + {0}" -f $modelDir)
        } else {
            Write-Warning ("未找到 Live2D 模型目录: {0}" -f $modelDir)
        }
    }

    # backend\models
    $srcModels = Join-Path $srcBackend "models"
    $dstModels = Join-Path $stage "backend\models"
    if (Test-Path -LiteralPath $srcModels) {
        Copy-WithRobocopy -Source $srcModels -Destination $dstModels
    } else {
        New-Item -ItemType Directory -Path $dstModels -Force | Out-Null
    }

    # 确保 SenseVoice 离线模型在包里
    $sttRel = "sensevoice-small-int8-2024-07-17"
    $dstStt = Join-Path $dstModels $sttRel
    if (-not ((Test-Path -LiteralPath (Join-Path $dstStt "model.int8.onnx")) -and
              (Test-Path -LiteralPath (Join-Path $dstStt "tokens.txt")))) {
        $agentRoot = Split-Path -Parent $root
        $candidates = @(
            (Join-Path $agentRoot "MyAgent\build\data\home\models\desktop-pet\$sttRel"),
            (Join-Path $agentRoot "Coopanion\build\data\home\models\desktop-pet\$sttRel")
        )
        $found = $null
        foreach ($c in $candidates) {
            if ((Test-Path -LiteralPath (Join-Path $c "model.int8.onnx")) -and
                (Test-Path -LiteralPath (Join-Path $c "tokens.txt"))) {
                $found = $c
                break
            }
        }
        if ($null -ne $found) {
            Write-Host ("  + SenseVoice 模型(来源: {0})" -f $found)
            New-Item -ItemType Directory -Path $dstStt -Force | Out-Null
            Copy-WithRobocopy -Source $found -Destination $dstStt
        } else {
            Write-Host "  本地未找到 SenseVoice 模型，开始联网下载 (ModelScope / HuggingFace 镜像)..."
            try {
                Download-SenseVoiceModel -TargetDir $dstStt
                Write-Host "  + SenseVoice 模型下载完成并校验通过"
            } catch {
                Write-Warning ("SenseVoice 模型下载失败: {0}" -f $_.Exception.Message)
                Write-Warning "运行时首次使用语音识别也会自动尝试下载；也可以手动放到 backend\models\sensevoice-small-int8-2024-07-17"
                New-Item -ItemType Directory -Path $dstStt -Force | Out-Null
            }
        }
    } else {
        Write-Host "  + SenseVoice 模型已从项目 backend\models 复制"
    }
}

# ---------- 6. 校验 ----------
Write-Host ""
Write-Host "[6/6] 校验打包内容" -ForegroundColor Green
$leak = Select-String -LiteralPath $dstConfig -Pattern 'sk-[A-Za-z0-9]{10,}' -ErrorAction SilentlyContinue
if ($null -ne $leak) {
    throw "校验失败: 打包后的 config.yaml 中仍检测到疑似真实 API Key，请检查源 config.yaml"
}
foreach ($forbidden in @(".venv", ".git", "backend\data")) {
    $p = Join-Path $stage $forbidden
    if (Test-Path -LiteralPath $p) {
        throw ("校验失败: 打包目录中不应包含 {0}" -f $forbidden)
    }
}
Write-Host "  校验通过: 无真实 API Key、无运行时数据、无 .venv/.git"

$stageSize = [long]0
$sum = (Get-ChildItem -LiteralPath $stage -Recurse -Force -File -ErrorAction SilentlyContinue |
    Measure-Object -Property Length -Sum).Sum
if ($null -ne $sum) { $stageSize = [long]$sum }
Write-Host ("  打包目录大小: {0}" -f (Format-Size $stageSize))

# ---------- 压缩 ----------
if (-not $SkipZip) {
    Write-Host ""
    Write-Host "正在压缩为 zip，模型较大时可能需要等待..." -ForegroundColor Yellow
    $zipPath = Join-Path $distDir ($pkgName + ".zip")
    if (Test-Path -LiteralPath $zipPath) {
        Remove-Item -LiteralPath $zipPath -Force
    }
    try {
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [System.IO.Compression.ZipFile]::CreateFromDirectory(
            $stage, $zipPath,
            [System.IO.Compression.CompressionLevel]::Optimal,
            $true
        )
    } catch {
        Write-Warning ("ZipFile 压缩失败，回退 Compress-Archive: {0}" -f $_.Exception.Message)
        Compress-Archive -Path $stage -DestinationPath $zipPath -CompressionLevel Optimal -Force
    }
    $zipSize = (Get-Item -LiteralPath $zipPath).Length
    Write-Host ""
    Write-Host "打包完成!" -ForegroundColor Cyan
    Write-Host ("  目录: {0}" -f $stage)
    Write-Host ("  压缩包: {0} ({1})" -f $zipPath, (Format-Size $zipSize))
} else {
    Write-Host ""
    Write-Host "打包完成(已跳过压缩)!" -ForegroundColor Cyan
    Write-Host ("  目录: {0}" -f $stage)
}

Write-Host ""
Write-Host "提醒: 包内 backend\config.yaml 已清空 Key，评审运行前请填入测试 Key。"
