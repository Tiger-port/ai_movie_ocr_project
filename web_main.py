import argparse
import os
import sys
import webbrowser
from src.web.app import create_app


def main():
    parser = argparse.ArgumentParser(description="身份证智能识别与按Excel自动重命名工具 - Web版")
    parser.add_argument("--host", default="127.0.0.1", help="监听地址 (默认 127.0.0.1)")
    parser.add_argument("--port", type=int, default=5000, help="监听端口 (默认 5000)")
    parser.add_argument("--config", default="config.yaml", help="配置文件路径")
    parser.add_argument("--no-browser", action="store_true", help="启动时不自动打开浏览器")
    args = parser.parse_args()

    app = create_app(args.config)

    url = f"http://{args.host}:{args.port}"

    banner = f"""
======================================================================
  [Web 网页版启动成功] 身份证识别与按 Excel 序号自动重命名系统
----------------------------------------------------------------------
  * 仪表盘与批处理:   {url}/
  * 分屏复核工作台:   {url}/review
  * Excel 名单管理:   {url}/roster
  * 结果报表与日志:   {url}/results
  * 模板与系统设置:   {url}/settings
----------------------------------------------------------------------
  * 正在为您打开浏览器界面... (如未自动打开请复制上方网址至浏览器)
  * 按 Ctrl+C 即可终止服务
======================================================================
"""
    print(banner)

    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass

    app.run(host=args.host, port=args.port, debug=False)


if __name__ == "__main__":
    main()

