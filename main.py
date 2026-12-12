import argparse
from pathlib import Path
import sys

from src.config.settings import AppConfig
from src.database.sqlite import TaskDatabase
from src.pipeline.processor import BatchVideoProcessor
from src.utils.logger import setup_logger


def parse_args():
    parser = argparse.ArgumentParser(
        description="视频身份证信息识别与按 Excel 序号自动重命名本地离线工具",
        formatter_class=argparse.RawTextHelpFormatter,
    )

    parser.add_argument(
        "--input", "-i",
        type=str,
        default=None,
        help="输入视频所在目录 (默认读取 config.yaml 中的 input_dir)",
    )
    parser.add_argument(
        "--excel", "-e",
        type=str,
        default=None,
        help="Excel 人员名单路径 (默认读取 data/list.xlsx)",
    )
    parser.add_argument(
        "--output", "-o",
        type=str,
        default=None,
        help="重命名后的视频输出目录 (默认读取 config.yaml 中的 output_dir)",
    )
    parser.add_argument(
        "--config", "-c",
        type=str,
        default="config.yaml",
        help="配置文件路径 (默认 config.yaml)",
    )
    parser.add_argument(
        "--resume", "-r",
        action="store_true",
        help="启用断点续跑模式，自动跳过此前已成功处理的视频",
    )
    parser.add_argument(
        "--review",
        action="store_true",
        help="查询待人工复核视频的任务列表并打印详情",
    )
    parser.add_argument(
        "--template", "-t",
        type=str,
        default=None,
        help="自定义重命名模板，例如: '{index}{name}{id_tail}' 或 '{index}-{name}'",
    )
    parser.add_argument(
        "--index-digits",
        type=str,
        default=None,
        help="序号补零位数: '3' 表示 001; '4' 表示 0001; 'original' 表示保持 Excel 原始文本",
    )
    parser.add_argument(
        "--id-tail-digits",
        type=int,
        default=None,
        help="身份证后几位提取位数 (用于 {id_tail}，如 4 或 6)",
    )
    parser.add_argument(
        "--project", "-p",
        type=str,
        default=None,
        help="指定运行 project/ 目录下的已有项目 (如 --project 批次1)",
    )
    parser.add_argument(
        "--new-project",
        type=str,
        default=None,
        help="在 project/ 目录下新建独立项目环境并初始化 Excel 模板 (如 --new-project 批次1)",
    )
    parser.add_argument(
        "--move",
        action="store_true",
        help="开启移动模式 (默认处于安全的复制模式，不改变原文件)",
    )
    parser.add_argument(
        "--safety-level",
        choices=["strict", "balanced", "relaxed"],
        default=None,
        help="匹配安全度: strict(严格) / balanced(标准) / relaxed(宽松:身份证对上直接过)",
    )
    parser.add_argument(
        "--web",
        action="store_true",
        help="启动本地 Web 网页版服务 (独立多页面与分屏复核)",
    )

    return parser.parse_args()


def main():
    if "--web" in sys.argv:
        from web_main import main as run_web
        try:
            run_web()
        except KeyboardInterrupt:
            print("\n[退出] Web 服务已停止。")
        sys.exit(0)

    # 若直接运行且未带参数，或显式传入 --tui，直接启动交互式终端应用
    if len(sys.argv) == 1 or "--tui" in sys.argv:
        from src.tui.app import run_tui
        try:
            run_tui()
        except KeyboardInterrupt:
            print("\n[退出] 用户中断。")
        sys.exit(0)

    args = parse_args()
    logger = setup_logger()

    # 0. 处理新建项目命令行指令
    if args.new_project:
        from src.project.manager import ProjectManager
        pm = ProjectManager()
        proj = pm.create_project(args.new_project)
        logger.info(f"✅ 新项目已创建成功: {proj.path.resolve()}")
        logger.info(f"   视频输入目录: {proj.input_dir.resolve()}")
        logger.info(f"   名单模板位置: {proj.excel_path.resolve()}")
        logger.info(f"   输出保存目录: {proj.output_dir.resolve()}")
        sys.exit(0)

    # 1. 加载配置
    cfg = AppConfig.load(args.config)

    # 若指定了 --project，挂载该项目的所有子目录与专属数据库
    if args.project:
        from src.project.manager import ProjectManager
        pm = ProjectManager()
        try:
            proj = pm.get_project_info(args.project)
            cfg = ProjectManager.apply_project_to_config(cfg, proj)
            logger.info(f"已挂载并锁定项目工作区: project/{proj.name}")
        except Exception as e:
            logger.error(f"加载项目失败: {e}")
            sys.exit(1)

    # 覆盖命令行指定参数
    if args.input:
        cfg.paths.input_dir = args.input
    if args.output:
        cfg.paths.output_dir = args.output
    if args.template:
        cfg.output.filename_template = args.template
    if args.index_digits is not None:
        cfg.output.index_digits = args.index_digits
    if args.id_tail_digits is not None:
        cfg.output.id_tail_digits = args.id_tail_digits
    if args.move:
        cfg.output.copy_mode = False
    if args.safety_level:
        cfg.matching.safety_level = args.safety_level

    # 2. 如果是 --review 查询复核任务
    if args.review:
        db = TaskDatabase(cfg.database.db_path)
        reviews = db.get_review_tasks()
        logger.info(f"=== 待人工复核视频列表 (共 {len(reviews)} 项) ===")
        if not reviews:
            logger.info("当前无待复核任务，所有视频均已成功处理或暂无任务。")
        else:
            for idx, r in enumerate(reviews, 1):
                logger.info(
                    f"[{idx}] 文件: {Path(r['file_path']).name} | "
                    f"识别姓名: {r.get('matched_name') or '无'} | "
                    f"复核原因: {r.get('error_message')} | "
                    f"存放路径: {r.get('final_filepath')}"
                )
        sys.exit(0)

    # 3. 确定 Excel 路径
    excel_path = Path(args.excel) if args.excel else Path(cfg.paths.data_dir) / "list.xlsx"
    if not excel_path.exists():
        logger.error(f"Excel 文件未找到: {excel_path}。请通过 --excel 指定或将其放置在 data/list.xlsx")
        sys.exit(1)

    # 4. 初始化流水线核心
    try:
        processor = BatchVideoProcessor(config=cfg, excel_path=excel_path)
    except Exception as e:
        logger.error(f"初始化处理流水线失败: {e}")
        sys.exit(1)

    # 5. 执行批量处理
    processor.process_all(input_dir=Path(cfg.paths.input_dir), resume=args.resume)


if __name__ == "__main__":
    main()

