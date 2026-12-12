@echo off
chcp 65001 >nul
setlocal

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" web_main.py %*
) else (
    python web_main.py %*
)

pause
endlocal
