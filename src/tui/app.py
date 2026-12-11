import datetime
import os
from pathlib import Path
import shutil
import sys
import time
from typing import List, Optional

import yaml
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.prompt import Prompt, Confirm, IntPrompt
from rich.progress import (
    Progress,
    SpinnerColumn,
    TextColumn,
    BarColumn,
    TaskProgressColumn,
    TimeRemainingColumn,
    TimeElapsedColumn,
)
from rich.text import Text

from ..config.settings import AppConfig
from ..database.sqlite import TaskDatabase
from ..identity.validator import IDCardValidator
from ..pipeline.processor import BatchVideoProcessor
from ..project.manager import ProjectManager, ProjectInfo


class TerminalApp:
    """
    终端交互式应用程序 (TUI)
    - 提供类似 GUI 的控制台交互控制面板
    - 独立项目多批次管理 (自动生成 input/output/review/data/list.xlsx 体系)
    - 实时进度条与动态统计卡片
    - 识别模式切换 (快速/标准/高精度)
    - 自定义无下划线模板与序号补零设置
    - 复核任务列表直观呈现
    """

    def __init__(self, config_path: str = "config.yaml"):
        self.console = Console()
        self.config_path = Path(config_path)
        self.cfg = AppConfig.load(self.config_path)
        self.mode = "标准"  # 快速 | 标准 | 高精度
        self.project_manager = ProjectManager(base_dir="project")
        self.active_project: Optional[ProjectInfo] = None

    def render_header(self) -> None:
        """渲染顶部标题面板"""
        self.console.clear()
        title_text = Text("视频身份证信息识别与按 Excel 序号自动重命名工具", style="bold cyan")
        subtitle = Text("本地离线版 | GPU 加速 | GB 11643-1999 校验", style="dim white")
        header_panel = Panel(
            Text.assemble(title_text, "\n", subtitle),
            border_style="bright_blue",
            padding=(1, 2),
        )
        self.console.print(header_panel)

    def render_status_overview(self) -> None:
        """渲染当前配置与状态表格"""
        db = TaskDatabase(self.cfg.database.db_path)
        summary = db.get_summary()

        proj_display = (
            f"[bold green]project/{self.active_project.name}[/bold green]"
            if self.active_project
            else "[dim yellow][全局根目录][/dim yellow]"
        )

        table = Table(title="当前运行环境与配置概览", border_style="blue", expand=True)
        table.add_column("配置项", style="cyan", width=22)
        table.add_column("当前设定值", style="yellow")
        table.add_column("状态/统计", style="green", width=25)

        table.add_row("当前活动项目", proj_display, f"历史总任务: {summary['TOTAL']} 个")
        table.add_row("输入媒体目录", str(self.cfg.paths.input_dir), f"成功匹配: [bold green]{summary['SUCCESS']}[/bold green] 个")
        table.add_row("输出保存目录", str(self.cfg.paths.output_dir), f"待复核项: [bold red]{summary['REVIEW']}[/bold red] 个")
        table.add_row("人工复核目录", str(self.cfg.paths.review_dir), f"处理失败: {summary['FAILED']} 个")
        table.add_row("Excel 名单路径", str(Path(self.cfg.paths.data_dir) / "list.xlsx"), f"GPU 加速: {'开启' if self.cfg.ocr.use_gpu else '关闭'}")
        table.add_row("当前识别模式", f"[bold magenta]{self.mode}[/bold magenta]", f"处理模式: {'复制(安全)' if self.cfg.output.copy_mode else '移动'}")
        
        # 模板与补零
        tpl_desc = f"{self.cfg.output.filename_template} (序号位数:{self.cfg.output.index_digits})"
        table.add_row("重命名模板", tpl_desc, f"身份证后位数: {self.cfg.output.id_tail_digits} 位")

        self.console.print(table)
        self.console.print()

    def run_main_menu(self) -> None:
        """主菜单循环"""
        while True:
            self.render_header()
            self.render_status_overview()

            self.console.print("[bold yellow]操作选项:[/bold yellow]")
            self.console.print("  [bold green][1][/bold green] 🚀 开始批量处理任务 (支持视频与各类照片图片)")
            self.console.print("  [bold green][2][/bold green] 📁 项目管理与工作区 (新建项目 / 切换批次 / 纯自定义路径)")
            self.console.print("  [bold green][3][/bold green] ⚙️  切换识别模式 (快速 / 标准 / 高精度)")
            self.console.print("  [bold green][4][/bold green] 🏷️  自定义重命名模板与序号补零")
            self.console.print("  [bold green][5][/bold green] 📋 查看人工复核任务详情 (Review List)")
            self.console.print("  [bold green][6][/bold green] 🔄 保存当前配置到 config.yaml")
            self.console.print("  [bold green][7][/bold green] 🌐 启动 Web 网页版 (浏览器独立多页面与分屏复核工作台)")
            self.console.print("  [bold red][0][/bold red] ❌ 退出程序 (Exit)")
            self.console.print()

            choice = Prompt.ask("请选择操作编号", choices=["1", "2", "3", "4", "5", "6", "7", "0"], default="1")

            if choice == "1":
                self.action_start_processing()
            elif choice == "2":
                self.action_project_menu()
            elif choice == "3":
                self.action_change_mode()
            elif choice == "4":
                self.action_change_template()
            elif choice == "5":
                self.action_view_reviews()
            elif choice == "6":
                self.save_config()
                self.console.print("[bold green]配置已成功写入 config.yaml！[/bold green]")
                time.sleep(1.2)
            elif choice == "7":
                self.action_start_web()
            elif choice == "0":
                self.console.print("[cyan]感谢使用，程序已安全退出。[/cyan]")
                break

    def action_start_web(self) -> None:
        """在浏览器中启动 Web 网页版"""
        self.console.print("\n[bold cyan]正在启动 Web 网页版服务并在浏览器中打开...[/bold cyan]")
        from web_main import main as run_web
        try:
            run_web()
        except KeyboardInterrupt:
            self.console.print("\n[yellow]Web 服务已停止。[/yellow]")
            time.sleep(1)

    def action_project_menu(self) -> None:
        """项目管理子菜单"""
        while True:
            self.console.clear()
            self.render_header()
            self.console.print("[bold cyan]=== 📁 项目管理与工作区 ===[/bold cyan]\n")

            cur_proj = self.active_project.name if self.active_project else "全局根目录模式"
            self.console.print(f"当前选定项目: [bold green]{cur_proj}[/bold green]\n")

            self.console.print("  [bold green][1][/bold green] ➕ 新建独立项目 (在 project/ 下自动创建完整文件夹与 Excel 模板)")
            self.console.print("  [bold green][2][/bold green] 📂 切换现有项目 (从 project/ 目录下选择已有批次)")
            self.console.print("  [bold green][3][/bold green] 🛠️  纯自定义路径模式 (指定任意文件夹组合，应对特殊需求)")
            self.console.print("  [bold green][4][/bold green] 🌐 恢复为根目录全局默认工作区")
            self.console.print("  [bold red][0][/bold red] ↩️  返回主菜单")
            self.console.print()

            sub_c = Prompt.ask("请选择", choices=["1", "2", "3", "4", "0"], default="1")

            if sub_c == "1":
                self.action_create_new_project()
                break
            elif sub_c == "2":
                self.action_switch_project()
                break
            elif sub_c == "3":
                self.action_custom_paths()
                break
            elif sub_c == "4":
                self.active_project = None
                self.cfg = AppConfig.load(self.config_path)
                self.console.print("[bold green]已恢复为根目录默认工作区！[/bold green]")
                time.sleep(1)
                break
            elif sub_c == "0":
                break

    def action_create_new_project(self) -> None:
        """新建项目向导"""
        self.console.print("\n[bold cyan]--- ➕ 新建项目 ---[/bold cyan]")
        default_name = f"batch_{datetime.datetime.now().strftime('%Y%m%d_%H%M')}"
        name = Prompt.ask("请输入新项目文件夹名称 (如 20260916_批次1)", default=default_name)

        try:
            proj = self.project_manager.create_project(name)
            self.active_project = proj
            self.cfg = ProjectManager.apply_project_to_config(self.cfg, proj)

            p_panel = Panel(
                f"[bold green]新项目创建成功！[/bold green]\n\n"
                f"📂 项目根路径: [yellow]{proj.path.resolve()}[/yellow]\n"
                f"🎬 请将视频放入: [cyan]{proj.input_dir.resolve()}[/cyan]\n"
                f"📊 请将名单填入: [cyan]{proj.excel_path.resolve()}[/cyan] (已生成现成模板)\n"
                f"📦 处理结果将保存至: [green]{proj.output_dir.resolve()}[/green]\n"
                f"⚠️  待复核视频分流至: [red]{proj.review_dir.resolve()}[/red]\n\n"
                f"[dim white]系统已自动将当前工作区切换到该项目！[/dim white]",
                border_style="bright_green",
                title="项目就绪",
            )
            self.console.print(p_panel)
            Prompt.ask("\n按 Enter 键继续")
        except Exception as e:
            self.console.print(f"[bold red]创建项目失败: {e}[/bold red]")
            Prompt.ask("\n按 Enter 键继续")

    def action_switch_project(self) -> None:
        """切换已有项目"""
        projects = self.project_manager.list_projects()
        if not projects:
            self.console.print("\n[yellow]project/ 目录下暂无任何已建项目，请先新建！[/yellow]")
            Prompt.ask("\n按 Enter 键继续")
            return

        table = Table(title="已建项目列表", border_style="cyan")
        table.add_column("编号", width=6)
        table.add_column("项目名称", style="bold green")
        table.add_column("创建时间", style="dim")
        table.add_column("待处理视频", style="yellow")
        table.add_column("Excel 名单人数", style="cyan")

        for idx, p in enumerate(projects, 1):
            table.add_row(
                str(idx),
                p.name,
                p.created_at,
                f"{p.video_count} 个",
                f"{p.excel_records_count} 人",
            )

        self.console.print(table)
        choices = [str(i) for i in range(1, len(projects) + 1)] + ["0"]
        c = Prompt.ask("请选择要切换的项目编号 (输入 0 取消)", choices=choices, default="1")

        if c != "0":
            sel_proj = projects[int(c) - 1]
            self.active_project = sel_proj
            self.cfg = ProjectManager.apply_project_to_config(self.cfg, sel_proj)
            self.console.print(f"[bold green]已成功切换到项目: {sel_proj.name}[/bold green]")
            time.sleep(1)

    def action_custom_paths(self) -> None:
        """纯自定义路径，应对特殊需求"""
        self.console.print("\n[bold cyan]--- 🛠️ 纯自定义路径模式 ---[/bold cyan]")
        new_in = Prompt.ask("输入视频目录 (input_videos)", default=self.cfg.paths.input_dir)
        new_out = Prompt.ask("输出保存目录 (output_videos)", default=self.cfg.paths.output_dir)
        new_rev = Prompt.ask("人工复核目录 (review)", default=self.cfg.paths.review_dir)
        new_data = Prompt.ask("Excel 所在目录 (data)", default=self.cfg.paths.data_dir)
        custom_db = Prompt.ask("SQLite 缓存库路径", default=self.cfg.database.db_path)

        self.cfg.paths.input_dir = new_in
        self.cfg.paths.output_dir = new_out
        self.cfg.paths.review_dir = new_rev
        self.cfg.paths.data_dir = new_data
        self.cfg.database.db_path = custom_db

        Path(new_in).mkdir(parents=True, exist_ok=True)
        Path(new_out).mkdir(parents=True, exist_ok=True)
        Path(new_rev).mkdir(parents=True, exist_ok=True)
        Path(new_data).mkdir(parents=True, exist_ok=True)

        self.active_project = None  # 标记为纯自定义模式
        self.console.print("[bold green]自定义路径已生效！[/bold green]")
        time.sleep(1)

    def action_change_mode(self) -> None:
        """模式设置"""
        self.console.print("\n[bold cyan]=== 选择识别模式 ===[/bold cyan]")
        self.console.print("  [1] ⚡ 快速模式 (步长2.5s，适合证件出现时间长、画质清晰视频)")
        self.console.print("  [2] 🎯 标准模式 (步长1.5s，前后精采0.25s，平衡度最佳，推荐)")
        self.console.print("  [3] 🔬 高精度模式 (步长1.0s，前后精采0.15s，最大候选帧数8，适合手持晃动/反光视频)")
        
        m = Prompt.ask("请选择模式", choices=["1", "2", "3"], default="2")
        if m == "1":
            self.mode = "快速"
            self.cfg.video.scan_interval = 2.5
            self.cfg.video.fine_interval = 0.35
            self.cfg.video.max_candidate_frames = 4
        elif m == "2":
            self.mode = "标准"
            self.cfg.video.scan_interval = 1.5
            self.cfg.video.fine_interval = 0.25
            self.cfg.video.max_candidate_frames = 6
        elif m == "3":
            self.mode = "高精度"
            self.cfg.video.scan_interval = 1.0
            self.cfg.video.fine_interval = 0.15
            self.cfg.video.max_candidate_frames = 8

        self.console.print(f"[bold green]已切换为: {self.mode}模式[/bold green]")
        time.sleep(1)

    def action_change_template(self) -> None:
        """重命名模板与序号格式化"""
        self.console.print("\n[bold cyan]=== 重命名格式与序号补零设置 ===[/bold cyan]")
        self.console.print("  [1] 无下划线直接连缀: 001张三1234.mp4  (模板: {index}{name}{id_tail}) [推荐]")
        self.console.print("  [2] 无下划线仅序号姓名: 001张三.mp4     (模板: {index}{name})")
        self.console.print("  [3] 连字符分隔模式:   001-张三-1234.mp4 (模板: {index}-{name}-{id_tail})")
        self.console.print("  [4] 下划线分隔模式:   001_张三_1234.mp4 (模板: {index}_{name}_{id_tail})")
        self.console.print("  [5] 自定义输入新模板")

        t_choice = Prompt.ask("请选择预设或自定义", choices=["1", "2", "3", "4", "5"], default="1")
        if t_choice == "1":
            self.cfg.output.filename_template = "{index}{name}{id_tail}"
        elif t_choice == "2":
            self.cfg.output.filename_template = "{index}{name}"
        elif t_choice == "3":
            self.cfg.output.filename_template = "{index}-{name}-{id_tail}"
        elif t_choice == "4":
            self.cfg.output.filename_template = "{index}_{name}_{id_tail}"
        elif t_choice == "5":
            custom_tpl = Prompt.ask("请输入自定义模板 (可用 {index}, {name}, {id_tail}, {id})", default=self.cfg.output.filename_template)
            self.cfg.output.filename_template = custom_tpl

        # 序号位数
        idx_opt = Prompt.ask(
            "序号位数控制 ('3'为001, '4'为0001, 'original'为严格保持Excel格式)",
            default=str(self.cfg.output.index_digits),
        )
        self.cfg.output.index_digits = idx_opt

        # 身份证后几位
        tail_opt = IntPrompt.ask("身份证末尾截取位数 ({id_tail})", default=self.cfg.output.id_tail_digits)
        self.cfg.output.id_tail_digits = tail_opt

        # 复制或移动
        cp_opt = Confirm.ask("处理模式是否使用安全复制模式? (选 No 则为移动文件)", default=self.cfg.output.copy_mode)
        self.cfg.output.copy_mode = cp_opt

        self.console.print("[bold green]命名规则设置已更新！[/bold green]")
        time.sleep(1)

    def action_view_reviews(self) -> None:
        """查看人工复核列表"""
        self.console.print("\n[bold cyan]=== 待人工复核视频清单 ===[/bold cyan]")
        db = TaskDatabase(self.cfg.database.db_path)
        reviews = db.get_review_tasks()

        if not reviews:
            self.console.print("[green]暂无需要人工复核的视频，所有任务处理完美！[/green]")
        else:
            table = Table(border_style="red", expand=True)
            table.add_column("No.", width=5)
            table.add_column("视频原名", style="cyan")
            table.add_column("捕获姓名", style="yellow", width=12)
            table.add_column("复核原因", style="red")
            table.add_column("归档路径", style="dim", overflow="ellipsis")

            for idx, r in enumerate(reviews, 1):
                table.add_row(
                    str(idx),
                    Path(r["file_path"]).name,
                    r.get("matched_name") or "未捕获",
                    r.get("error_message") or "未知",
                    r.get("final_filepath") or "",
                )
            self.console.print(table)

        Prompt.ask("\n按 Enter 键返回主菜单")

    def save_config(self) -> None:
        """将当前内存配置持久化至 yaml"""
        data = {
            "video": {
                "scan_interval": self.cfg.video.scan_interval,
                "fine_interval": self.cfg.video.fine_interval,
                "fine_window": self.cfg.video.fine_window,
                "blur_threshold": self.cfg.video.blur_threshold,
                "max_candidate_frames": self.cfg.video.max_candidate_frames,
            },
            "ocr": {
                "use_gpu": self.cfg.ocr.use_gpu,
                "gpu_id": self.cfg.ocr.gpu_id,
                "gpu_mem": self.cfg.ocr.gpu_mem,
                "use_angle_cls": self.cfg.ocr.use_angle_cls,
                "det_db_thresh": self.cfg.ocr.det_db_thresh,
                "det_db_box_thresh": self.cfg.ocr.det_db_box_thresh,
                "rec_confidence_threshold": self.cfg.ocr.rec_confidence_threshold,
            },
            "identity": {
                "strict_mod11": self.cfg.identity.strict_mod11,
                "verify_birth_date": self.cfg.identity.verify_birth_date,
                "auto_correct_confusable": self.cfg.identity.auto_correct_confusable,
                "min_name_length": self.cfg.identity.min_name_length,
                "max_name_length": self.cfg.identity.max_name_length,
            },
            "matching": {
                "high_threshold": self.cfg.matching.high_threshold,
                "medium_threshold": self.cfg.matching.medium_threshold,
                "allow_medium_auto": self.cfg.matching.allow_medium_auto,
                "excel_id_column": self.cfg.matching.excel_id_column,
                "excel_name_column": self.cfg.matching.excel_name_column,
                "excel_index_column": self.cfg.matching.excel_index_column,
            },
            "output": {
                "copy_mode": self.cfg.output.copy_mode,
                "filename_template": self.cfg.output.filename_template,
                "index_digits": self.cfg.output.index_digits,
                "id_tail_digits": self.cfg.output.id_tail_digits,
                "conflict_suffix_format": self.cfg.output.conflict_suffix_format,
            },
            "privacy": {
                "mask_id_in_log": self.cfg.privacy.mask_id_in_log,
                "mask_id_in_csv": self.cfg.privacy.mask_id_in_csv,
            },
            "database": {
                "db_path": self.cfg.database.db_path,
            },
            "paths": {
                "input_dir": self.cfg.paths.input_dir,
                "output_dir": self.cfg.paths.output_dir,
                "review_dir": self.cfg.paths.review_dir,
                "data_dir": self.cfg.paths.data_dir,
                "logs_dir": self.cfg.paths.logs_dir,
                "cache_dir": self.cfg.paths.cache_dir,
            },
        }
        with open(self.config_path, "w", encoding="utf-8") as f:
            yaml.dump(data, f, allow_unicode=True, default_flow_style=False)

    def action_start_processing(self) -> None:
        """执行批处理并显示实时进度条"""
        self.console.clear()
        self.render_header()

        in_dir = Path(self.cfg.paths.input_dir)
        excel_path = Path(self.cfg.paths.data_dir) / "list.xlsx"

        if not in_dir.exists():
            self.console.print(f"[bold red]错误: 视频输入目录不存在: {in_dir}[/bold red]")
            Prompt.ask("\n按 Enter 键返回")
            return

        if not excel_path.exists():
            self.console.print(f"[bold red]错误: Excel 人员名单不存在: {excel_path}[/bold red]")
            Prompt.ask("\n按 Enter 键返回")
            return

        media_files = [
            p for p in in_dir.iterdir()
            if p.is_file() and p.suffix.lower() in BatchVideoProcessor.SUPPORTED_EXTENSIONS
        ]

        if not media_files:
            self.console.print(f"[yellow]在 {in_dir} 中未找到任何可处理的媒体文件 (支持视频与各类照片图片)！[/yellow]")
            Prompt.ask("\n按 Enter 键返回")
            return

        resume = Confirm.ask("是否开启断点续跑 (跳过此前已成功处理项)?", default=True)

        self.console.print(f"\n[bold green]🚀 开始处理，共找到 {len(media_files)} 个媒体文件 (视频/照片)...[/bold green]\n")

        processor = BatchVideoProcessor(config=self.cfg, excel_path=excel_path)

        success_count = 0
        review_count = 0
        failed_count = 0

        # Rich 实时动态进度展示
        with Progress(
            SpinnerColumn(),
            TextColumn("[bold cyan]{task.description}[/bold cyan]"),
            BarColumn(bar_width=40, complete_style="green", finished_style="bright_green"),
            TaskProgressColumn(),
            TextColumn("• [yellow]{task.completed}/{task.total} 文件[/yellow]"),
            TimeElapsedColumn(),
            TimeRemainingColumn(),
            console=self.console,
        ) as progress:
            task = progress.add_task("批量识别与重命名...", total=len(media_files))

            for m_path in media_files:
                progress.update(task, description=f"处理中: [white]{m_path.name}[/white]")
                res = processor.process_single_file(m_path, resume=resume)

                st = res.get("status")
                if st == "SUCCESS":
                    success_count += 1
                elif st == "REVIEW":
                    review_count += 1
                else:
                    failed_count += 1

                progress.advance(task)

        # 处理完成总结
        self.console.print("\n[bold green]🎉 批处理任务执行完毕！[/bold green]\n")
        
        stat_table = Table(title="本次任务处理统计汇总", border_style="bright_green")
        stat_table.add_column("指标", style="cyan")
        stat_table.add_column("数值", style="yellow")

        stat_table.add_row("扫描媒体总数", str(len(media_files)))
        stat_table.add_row("成功自动重命名 (SUCCESS)", f"[bold green]{success_count}[/bold green]")
        stat_table.add_row("需人工复核 (REVIEW)", f"[bold red]{review_count}[/bold red]")
        stat_table.add_row("处理失败 (FAILED)", str(failed_count))
        stat_table.add_row("结果保存位置", str(Path(self.cfg.paths.logs_dir) / "results.csv"))

        self.console.print(stat_table)
        Prompt.ask("\n按 Enter 键返回主菜单")


def run_tui():
    app = TerminalApp()
    app.run_main_menu()


if __name__ == "__main__":
    run_tui()
