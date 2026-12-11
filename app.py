"""
视频身份证信息识别与按 Excel 序号自动重命名 - 交互式终端应用入口
直接运行: python app.py
"""
import sys
from src.tui.app import run_tui

if __name__ == "__main__":
    try:
        run_tui()
    except KeyboardInterrupt:
        print("\n[退出] 用户已中断退出。")
        sys.exit(0)

