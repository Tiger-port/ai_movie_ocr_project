#!/usr/bin/env bash
set -e

echo "===================================================================="
echo "  身份证识别与重命名工具 - Linux/macOS 环境体检与一键安装脚本"
echo "===================================================================="

if ! command -v python3 >/dev/null 2>&1; then
    echo "[错误] 未检测到 python3，请先安装 Python 3.10 ~ 3.12。"
    exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
    echo "[信息] 正在创建独立虚拟环境 .venv ..."
    python3 -m venv .venv
else
    echo "[信息] 复用已有虚拟环境 .venv"
fi

.venv/bin/python setup_env.py --interactive
echo ""
echo "[提示] 启动 Web 网页版: .venv/bin/python web_main.py"
