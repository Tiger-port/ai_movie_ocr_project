import datetime
from dataclasses import dataclass
import json
from pathlib import Path
import shutil
from typing import Dict, List, Optional, Union
import openpyxl

from ..config.settings import AppConfig


@dataclass
class ProjectInfo:
    name: str
    path: Path
    input_dir: Path
    output_dir: Path
    review_dir: Path
    data_dir: Path
    logs_dir: Path
    cache_dir: Path
    excel_path: Path
    created_at: str
    video_count: int = 0
    excel_records_count: int = 0


class ProjectManager:
    """
    独立项目管理系统
    - 在 project/ 目录下自动化创建独立的自包含批处理环境
    - 自动创建 input_videos, output_videos, review, data, logs, cache 结构
    - 自动放置预置的标准 Excel 名单模板 (data/list.xlsx)
    - 使得每个批次拥有独立的数据库缓存、日志与输出目录，互不干扰
    - 兼顾纯自定义模式：支持任意外部路径组合
    """

    DEFAULT_BASE_DIR = Path("project")

    def __init__(self, base_dir: Optional[Union[str, Path]] = None):
        self.base_dir = Path(base_dir) if base_dir else self.DEFAULT_BASE_DIR
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def create_project(
        self,
        name: Optional[str] = None,
        template_excel: Optional[Union[str, Path]] = None,
    ) -> ProjectInfo:
        """
        创建新项目：自动生成规范子目录与标准 Excel 模板
        """
        if not name or not name.strip():
            # 默认以日期时间命名，如 batch_20260916_1545
            now_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            name = f"batch_{now_str}"

        # 清洗项目名称，避免非法字符
        clean_name = "".join(c for c in name.strip() if c not in '<>:"/\\|?*')
        proj_dir = self.base_dir / clean_name
        proj_dir.mkdir(parents=True, exist_ok=True)

        input_dir = proj_dir / "input_videos"
        output_dir = proj_dir / "output_videos"
        review_dir = proj_dir / "review"
        data_dir = proj_dir / "data"
        logs_dir = proj_dir / "logs"
        cache_dir = proj_dir / "cache"

        for d in [input_dir, output_dir, review_dir, data_dir, logs_dir, cache_dir]:
            d.mkdir(parents=True, exist_ok=True)

        # 放置 Excel 名单模板
        target_excel = data_dir / "list.xlsx"
        if template_excel and Path(template_excel).exists():
            shutil.copy2(template_excel, target_excel)
        elif not target_excel.exists():
            # 自动生成标准空白模板
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "人员名单"
            ws.append(["序号", "姓名", "身份证号"])
            ws.append(["001", "示例人员", "11010119900307002X"])
            wb.save(target_excel)

        # 保存项目元数据
        meta_file = proj_dir / "project.json"
        now_dt = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        meta_data = {
            "name": clean_name,
            "created_at": now_dt,
            "version": "1.0.0",
        }
        with open(meta_file, "w", encoding="utf-8") as f:
            json.dump(meta_data, f, ensure_ascii=False, indent=2)

        return self.get_project_info(clean_name)

    def get_project_info(self, name: str) -> ProjectInfo:
        """获取指定项目的结构与统计信息"""
        proj_dir = self.base_dir / name
        if not proj_dir.exists():
            raise FileNotFoundError(f"项目目录不存在: {proj_dir}")

        input_dir = proj_dir / "input_videos"
        output_dir = proj_dir / "output_videos"
        review_dir = proj_dir / "review"
        data_dir = proj_dir / "data"
        logs_dir = proj_dir / "logs"
        cache_dir = proj_dir / "cache"
        excel_path = data_dir / "list.xlsx"

        # 媒体文件数统计 (视频 + 照片)
        media_exts = {
            ".mp4", ".avi", ".mov", ".mkv", ".flv", ".wmv", ".m4v",
            ".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"
        }
        video_count = 0
        if input_dir.exists():
            video_count = len([p for p in input_dir.iterdir() if p.is_file() and p.suffix.lower() in media_exts])

        # Excel 记录数统计
        records_count = 0
        if excel_path.exists():
            try:
                wb = openpyxl.load_workbook(excel_path, read_only=True)
                ws = wb.active
                records_count = max(0, ws.max_row - 1) if ws.max_row else 0
                wb.close()
            except Exception:
                pass

        meta_file = proj_dir / "project.json"
        created_at = "未知"
        if meta_file.exists():
            try:
                with open(meta_file, "r", encoding="utf-8") as f:
                    created_at = json.load(f).get("created_at", "未知")
            except Exception:
                pass

        return ProjectInfo(
            name=name,
            path=proj_dir,
            input_dir=input_dir,
            output_dir=output_dir,
            review_dir=review_dir,
            data_dir=data_dir,
            logs_dir=logs_dir,
            cache_dir=cache_dir,
            excel_path=excel_path,
            created_at=created_at,
            video_count=video_count,
            excel_records_count=records_count,
        )

    def list_projects(self) -> List[ProjectInfo]:
        """列出 project/ 目录下所有有效项目"""
        if not self.base_dir.exists():
            return []

        projects = []
        for d in sorted(self.base_dir.iterdir()):
            if d.is_dir():
                try:
                    projects.append(self.get_project_info(d.name))
                except Exception:
                    continue
        return projects

    @classmethod
    def apply_project_to_config(cls, cfg: AppConfig, proj_info: ProjectInfo) -> AppConfig:
        """将项目路径挂载到应用配置中"""
        cfg.paths.input_dir = str(proj_info.input_dir)
        cfg.paths.output_dir = str(proj_info.output_dir)
        cfg.paths.review_dir = str(proj_info.review_dir)
        cfg.paths.data_dir = str(proj_info.data_dir)
        cfg.paths.logs_dir = str(proj_info.logs_dir)
        cfg.paths.cache_dir = str(proj_info.cache_dir)
        cfg.database.db_path = str(proj_info.cache_dir / "task_cache.db")
        return cfg

