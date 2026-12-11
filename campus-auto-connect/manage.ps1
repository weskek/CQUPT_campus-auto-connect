param([ValidateSet('Start','Stop','Status','Once','Check','Setup','EnableStartup','DisableStartup')][string]$Action = 'Start')
$ErrorActionPreference = 'Stop'
$env:PYTHONIOENCODING = 'utf-8'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding
$scriptPath = Join-Path $PSScriptRoot 'campus_connect.py'
$runtime = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'runtime.json') -Raw | ConvertFrom-Json
$pythonPath = $runtime.python
$pythonwPath = Join-Path (Split-Path -Parent $pythonPath) 'pythonw.exe'
$startupPath = Join-Path ([Environment]::GetFolderPath('Startup')) 'CampusAutoConnect.vbs'
switch ($Action) {
    'Start' {
        if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'credentials.bin'))) { throw 'Run setup.cmd first.' }
        if (-not (Test-Path -LiteralPath $pythonwPath)) { throw 'pythonw.exe was not found.' }
        Start-Process -FilePath $pythonwPath -ArgumentList ('-B "' + $scriptPath + '" --supervise') -WorkingDirectory $PSScriptRoot -WindowStyle Hidden
        Write-Host 'Background start requested. See campus.log for status.'
    }
    'Stop' {
        [IO.File]::WriteAllText((Join-Path $PSScriptRoot 'stop.flag'), 'stop')
        Write-Host 'Stop requested. Pending browser or network actions will finish first.'
    }
    'Status' {
        $running = @(Get-CimInstance Win32_Process | Where-Object { $_.Name -match '^pythonw?\.exe$' -and $_.CommandLine -and $_.CommandLine.Contains($scriptPath) })
        if ($running.Count) { Write-Host 'Running'; $running | Select-Object ProcessId,Name } else { Write-Host 'Stopped' }
        $log = Join-Path $PSScriptRoot 'campus.log'
        if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Tail 8 -Encoding UTF8 }
        $watchdogLog = Join-Path $PSScriptRoot 'watchdog.log'
        if (Test-Path -LiteralPath $watchdogLog) { Get-Content -LiteralPath $watchdogLog -Tail 5 -Encoding UTF8 }
    }
    'Once' { & $pythonPath -B $scriptPath --once; exit $LASTEXITCODE }
    'Check' { & $pythonPath -B $scriptPath --check; exit $LASTEXITCODE }
    'Setup' { & $pythonPath -B $scriptPath --setup; exit $LASTEXITCODE }
    'EnableStartup' {
        $managerPath = Join-Path $PSScriptRoot 'manage.ps1'
        $line = 'CreateObject("WScript.Shell").Run "powershell.exe -NoProfile -ExecutionPolicy Bypass -File ""' + $managerPath.Replace('"','""') + '"" -Action Start", 0, False'
        # VBS with UTF-16 LE BOM supports non-ASCII Windows paths.
        [IO.File]::WriteAllText($startupPath, $line, [Text.Encoding]::Unicode)
        Write-Host 'Enabled startup for the current Windows user.'
    }
    'DisableStartup' {
        if (Test-Path -LiteralPath $startupPath) { Remove-Item -LiteralPath $startupPath }
        Write-Host 'Disabled startup. Use stop.cmd to stop the current process.'
    }
}
