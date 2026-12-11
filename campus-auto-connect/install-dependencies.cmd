@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$r=Get-Content -LiteralPath '%~dp0runtime.json' -Raw|ConvertFrom-Json; & $r.python -m pip install -r '%~dp0requirements.txt'"
pause
