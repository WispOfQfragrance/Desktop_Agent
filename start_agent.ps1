# 用系统基础 Python 启动 MyAgent(复用 .venv 的依赖包)。
# 原因:本机环境下 .venv\Scripts\python.exe 进程打开 DirectShow 摄像头会被拒绝,
# 而系统基础 Python 可以正常打开摄像头。
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvCfg = Join-Path $root ".venv\pyvenv.cfg"
$homeLine = Get-Content $venvCfg | Where-Object { $_ -match '^\s*home\s*=' } | Select-Object -First 1
$pyHome = ($homeLine -replace '^\s*home\s*=\s*', '').Trim()
$basePython = Join-Path $pyHome "python.exe"

if (-not (Test-Path $basePython)) {
    throw "找不到基础 Python: $basePython"
}

$env:PYTHONPATH = Join-Path $root ".venv\Lib\site-packages"
& $basePython (Join-Path $root "backend\run_app.py")
