@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1

echo ====================================================================
echo   ID-OCR Environment Check and One-Click Installer
echo ====================================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python not found. Please install Python 3.10 - 3.12 and add it to PATH.
    echo Download: https://www.python.org/downloads/
    pause
    exit /b 1
)

python --version

if not exist ".venv\Scripts\python.exe" (
    echo [INFO] Creating virtual environment .venv ...
    python -m venv .venv
    if errorlevel 1 (
        echo [ERROR] Failed to create .venv. Please check your Python installation.
        pause
        exit /b 1
    )
) else (
    echo [INFO] Using existing virtual environment .venv
)

echo.
".venv\Scripts\python.exe" setup_env.py --interactive

echo.
echo [DONE] You can now double-click start_web.bat to launch the Web UI.
pause
endlocal
