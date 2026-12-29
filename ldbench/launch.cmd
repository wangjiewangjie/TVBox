@echo off
setlocal
cd /d "%~dp0.."
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -X utf8 -m ldbench panel --open %*
) else (
    where py.exe >nul 2>&1
    if errorlevel 1 (
        python -X utf8 -m ldbench panel --open %*
    ) else (
        py -3 -X utf8 -m ldbench panel --open %*
    )
)
if errorlevel 1 pause
endlocal
