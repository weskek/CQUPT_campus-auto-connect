param([string]$PythonPath)
$ErrorActionPreference = 'Stop'
$env:PYTHONIOENCODING = 'utf-8'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding

if (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'CampusConnect.exe')) {
    Write-Host '这是免 Python 版，依赖已经包含，无需安装 Python 或 pip 库。'
    exit 0
}

function Resolve-Python([string]$Candidate, [string[]]$PrefixArgs = @()) {
    try {
        $json = & $Candidate @PrefixArgs -c "import json,sys,struct; print(json.dumps(dict(path=sys.executable,ok=sys.version_info >= (3,10) and struct.calcsize('P')==8)))" 2>$null
        if ($LASTEXITCODE -eq 0) { $info = $json | ConvertFrom-Json; if ($info.ok) { return $info.path } }
    } catch {}
    return $null
}

$selectedPython = $null
if ($PythonPath) { $selectedPython = Resolve-Python $PythonPath }
if (-not $selectedPython) {
    $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($launcher) { $selectedPython = Resolve-Python $launcher.Source @('-3') }
}
if (-not $selectedPython) {
    $pythonCommand = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($pythonCommand -and $pythonCommand.Source -notmatch '\\WindowsApps\\') { $selectedPython = Resolve-Python $pythonCommand.Source }
}
if (-not $selectedPython) {
    Write-Host '需要 64 位 Python 3.10 或以上版本。可使用 python.org 的 Python，或已安装的 Conda 环境。'
    $manualPath = (Read-Host '请输入 python.exe 的完整路径').Trim('"')
    $selectedPython = Resolve-Python $manualPath
}
if (-not $selectedPython) { throw '没有找到可用的 64 位 Python 3.10+。' }

$venvPath = Join-Path $PSScriptRoot '.venv'
$venvPython = Join-Path $venvPath 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPython)) {
    Write-Host '正在为此程序创建独立的 Python 环境……'
    & $selectedPython -m venv $venvPath
    if ($LASTEXITCODE -ne 0) { throw '创建独立环境失败，请检查 Python 的 venv 模块。' }
}
Write-Host '正在安装 Playwright 及其依赖。首次安装需要联网……'
& $venvPython -m pip install --index-url https://pypi.tuna.tsinghua.edu.cn/simple --timeout 30 --retries 2 -r (Join-Path $PSScriptRoot 'requirements.txt')
if ($LASTEXITCODE -ne 0) { throw '依赖安装失败。请先确保网络可用，然后重新运行。' }
& $venvPython -c "from playwright.sync_api import sync_playwright; import greenlet; print('Dependencies OK')"
if ($LASTEXITCODE -ne 0) { throw '依赖导入检查失败。' }
$runtimeJson = @{ python = $venvPython } | ConvertTo-Json
[IO.File]::WriteAllText((Join-Path $PSScriptRoot 'runtime.json'), $runtimeJson, [Text.UTF8Encoding]::new($false))
Write-Host '依赖安装完成。接下来运行“1-配置账号密码.cmd”。无需手动激活环境。'
