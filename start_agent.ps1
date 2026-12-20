# 统一使用项目 .venv 中的 Python 启动 Desktop Agent
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvDir = Join-Path $root ".venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"

if (-not (Test-Path -LiteralPath $venvPython)) {
    throw "找不到虚拟环境 Python: $venvPython`n请先在项目目录创建虚拟环境并安装依赖:`n  python -m venv .venv`n  .\.venv\Scripts\python.exe -m pip install -r requirements.txt"
}

# 让应用及其子进程(如 Agent 执行命令、办公文档转换)都优先使用 .venv 里的 Python
$env:VIRTUAL_ENV = $venvDir
$env:PATH = (Join-Path $venvDir "Scripts") + ";" + $env:PATH
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue

& $venvPython (Join-Path $root "backend\run_app.py") @args
exit $LASTEXITCODE
