@echo off
chcp 65001 >nul
setlocal

echo ====================================================================
echo   身份证识别与重命名工具 - Windows 环境体检与一键安装脚本
echo ====================================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [错误] 未检测到 Python，请先安装 Python 3.10 ~ 3.12 并勾选 "Add Python to PATH"。
    echo 下载地址: https://www.python.org/downloads/
    pause
    exit /b 1
)

for /f "delims=" %%v in ('python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')"') do set PYVER=%%v
echo [信息] 检测到系统 Python 版本: %PYVER%

if not exist ".venv\Scripts\python.exe" (
    echo [信息] 正在创建独立虚拟环境 .venv ...
    python -m venv .venv
    if errorlevel 1 (
        echo [错误] 创建虚拟环境失败，请检查 Python 安装是否完整。
        pause
        exit /b 1
    )
) else (
    echo [信息] 复用已有虚拟环境 .venv
)

echo.
".venv\Scripts\python.exe" setup_env.py --interactive

echo.
echo [提示] 安装完成后，可双击 start_web.bat 启动 Web 网页工作台。
pause
endlocal
