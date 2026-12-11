param([ValidateSet('Start','Stop','Status','Once','Check','Setup','SelfTest','EnableStartup','DisableStartup')][string]$Action = 'Start')
$ErrorActionPreference = 'Stop'
$env:PYTHONIOENCODING = 'utf-8'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
$exePath = Join-Path $PSScriptRoot 'CampusConnect.exe'
$scriptPath = Join-Path $PSScriptRoot 'campus_connect.py'
$isPackaged = Test-Path -LiteralPath $exePath
$startupPath = Join-Path ([Environment]::GetFolderPath('Startup')) 'CampusAutoConnect.vbs'

function Get-CampusProcesses {
    @(Get-CimInstance Win32_Process | Where-Object {
        ($_.Name -eq 'CampusConnect.exe' -and $_.ExecutablePath -eq $exePath) -or
        ($_.Name -match '^pythonw?\.exe$' -and $_.CommandLine -and $_.CommandLine.Contains($scriptPath))
    })
}

if ($Action -in @('Start','Once','Check','Setup','SelfTest')) {
    if ($isPackaged) { $runner = $exePath; $prefixArgs = @() }
    else {
        $runtimePath = Join-Path $PSScriptRoot 'runtime.json'
        if (-not (Test-Path -LiteralPath $runtimePath)) { throw '请先运行“0-安装源码版依赖.cmd”。' }
        $runtime = Get-Content -LiteralPath $runtimePath -Raw -Encoding UTF8 | ConvertFrom-Json
        $runner = $runtime.python
        if (-not (Test-Path -LiteralPath $runner)) { throw 'Python 环境不存在，请重新安装源码版依赖。' }
        $prefixArgs = @('-B', $scriptPath)
    }
}

switch ($Action) {
    'Start' {
        if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'credentials.bin'))) { throw '请先运行“1-配置账号密码.cmd”。' }
        if (@(Get-CampusProcesses).Count) { Write-Host '程序已经在运行，无需重复启动。'; break }
        if ($isPackaged) { $backgroundRunner = $runner; $backgroundArgs = '--supervise' }
        else {
            $backgroundRunner = Join-Path (Split-Path -Parent $runner) 'pythonw.exe'
            if (-not (Test-Path -LiteralPath $backgroundRunner)) { throw '没有找到 pythonw.exe，请重新安装 Python 环境。' }
            $backgroundArgs = '-B "' + $scriptPath + '" --supervise'
        }
        Start-Process -FilePath $backgroundRunner -ArgumentList $backgroundArgs -WorkingDirectory $PSScriptRoot -WindowStyle Hidden
        Write-Host '已请求后台启动。可运行“3-查看运行状态.cmd”确认。'
    }
    'Stop' {
        [IO.File]::WriteAllText((Join-Path $PSScriptRoot 'stop.flag'), 'stop')
        Write-Host '已请求停止。正在进行的网页或网络操作结束后退出，不会再次自动重启。'
    }
    'Status' {
        $processes = @(Get-CampusProcesses)
        if ($processes.Count) { Write-Host ('正在运行，进程数：' + $processes.Count); $processes | Select-Object ProcessId,Name }
        else { Write-Host '程序已停止。' }
        foreach ($logName in @('campus.log','watchdog.log')) {
            $logPath = Join-Path $PSScriptRoot $logName
            if (Test-Path -LiteralPath $logPath) { Write-Host $logName; Get-Content -LiteralPath $logPath -Tail 8 -Encoding UTF8 }
        }
    }
    'Setup' { & $runner @prefixArgs --setup; exit $LASTEXITCODE }
    'Once' { & $runner @prefixArgs --once; exit $LASTEXITCODE }
    'Check' { & $runner @prefixArgs --check; exit $LASTEXITCODE }
    'SelfTest' { & $runner @prefixArgs --self-test; exit $LASTEXITCODE }
    'EnableStartup' {
        if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'credentials.bin'))) { throw '请先配置自己的账号密码。' }
        $managerPath = Join-Path $PSScriptRoot 'manage.ps1'
        $line = 'CreateObject("WScript.Shell").Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -File ""' + $managerPath.Replace('"','""') + '"" -Action Start", 0, False'
        [IO.File]::WriteAllText($startupPath, $line, [Text.Encoding]::Unicode)
        Write-Host '已启用当前 Windows 用户登录后自动启动。请不要移动此文件夹。'
    }
    'DisableStartup' {
        if (Test-Path -LiteralPath $startupPath) { Remove-Item -LiteralPath $startupPath }
        Write-Host '已取消登录后自动启动。如需停止当前进程，请运行停止程序。'
    }
}
