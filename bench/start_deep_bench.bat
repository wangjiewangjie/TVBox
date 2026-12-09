@echo off
cd /d "%~dp0\.."
title MuMu Deep Bench
echo ========== MuMu Deep Bench RESTART ==========
echo.

echo [0] kill old python / adb ...
taskkill /F /IM python.exe /T >nul 2>&1
taskkill /F /IM adb.exe /T >nul 2>&1
timeout /t 2 /nobreak >nul

echo [0b] clear old progress ...
if exist "bench\mumu_deep_progress.json" del /f /q "bench\mumu_deep_progress.json"
if exist "bench\mumu_deep.json" del /f /q "bench\mumu_deep.json"
if exist "bench\mumu_deep.html" del /f /q "bench\mumu_deep.html"
if exist "bench\mumu_deep.csv" del /f /q "bench\mumu_deep.csv"
if exist "bench\mumu_deep.xlsx" del /f /q "bench\mumu_deep.xlsx"

set ADB=C:\Code\HBuilderX\plugins\launcher-tools\tools\adbs\adb.exe
"%ADB%" kill-server >nul 2>&1
"%ADB%" start-server
echo.
"%ADB%" devices
echo.
echo Need emulator-5554 device above. Open MuMu first if missing.
echo.

echo [1] local serve :8766 ...
powershell -NoProfile -Command "try{(Invoke-WebRequest http://127.0.0.1:8766/tvbox-merged.json -UseBasicParsing -TimeoutSec 2).StatusCode}catch{Start-Process python -ArgumentList 'bench/mumu_serve.py' -WorkingDirectory '%cd%' -WindowStyle Minimized; 'started serve'}"
timeout /t 2 /nobreak >nul

echo [2] forward + start TVBox ...
"%ADB%" -s emulator-5554 forward tcp:19978 tcp:9978
"%ADB%" -s emulator-5554 shell am start -n com.github.tvbox.osc.jun/com.github.tvbox.osc.ui.activity.HomeActivity
pip install openpyxl -q >nul 2>&1

echo [3] run deep bench (1-2 hours, keep this window open) ...
echo progress: bench\mumu_deep_progress.json
echo report:   bench\mumu_deep.html
echo.
python -u bench\mumu_deep.py
echo.
echo ========== DONE errorlevel=%ERRORLEVEL% ==========
echo Open: %cd%\bench\mumu_deep.html
pause
