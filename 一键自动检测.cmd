@echo off
setlocal
cd /d "%~dp0"
call ldbench\launch.cmd --autostart %*
endlocal
