import os
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional

from ..config.settings import AppConfig
from ..database.sqlite import TaskDatabase
from ..project.manager import ProjectInfo, ProjectManager


class WebAppState:
    """Web 应用共享运行时状态管理器（替代 create_app 闭包全局变量）"""

    def __init__(self, config_path: str = "config.yaml", projects_root: str = "project"):
        self.cfg_file = Path(config_path)
        self.current_cfg: AppConfig = AppConfig.load(self.cfg_file)
        self.project_mgr = ProjectManager(projects_root)

        # 默认选定最新项目，若无则使用全局配置
        all_projects = self.project_mgr.list_projects()
        self.active_project: Optional[ProjectInfo] = None
        if all_projects:
            self.active_project = all_projects[0]
            self.current_cfg = ProjectManager.apply_project_to_config(
                self.current_cfg, self.active_project
            )

        # 批处理后台线程与状态同步
        self.batch_lock = threading.Lock()
        self.batch_state: Dict[str, object] = {
            "running": False,
            "stopped": False,
            "progress": 0,
            "total": 0,
            "current_file": "",
            "success_count": 0,
            "review_count": 0,
            "failed_count": 0,
            "logs": [],
        }

        # 空闲自动关机配置（环境变量 IDLE_SHUTDOWN_MINUTES，0 为禁用）
        self.idle_shutdown_minutes: int = int(os.environ.get("IDLE_SHUTDOWN_MINUTES", "30"))
        self.last_activity_ts: float = time.time()

    def touch_activity(self) -> None:
        """每次收到 HTTP 请求时更新活跃时间戳"""
        self.last_activity_ts = time.time()

    def start_idle_watchdog(self) -> None:
        """启动后台守护线程：检测空闲超时并自动关闭服务"""
        if self.idle_shutdown_minutes <= 0:
            return

        def _idle_watchdog():
            while True:
                time.sleep(60)
                if self.idle_shutdown_minutes <= 0:
                    continue
                if self.batch_state.get("running"):
                    self.touch_activity()
                    continue
                idle_sec = time.time() - self.last_activity_ts
                if idle_sec >= self.idle_shutdown_minutes * 60:
                    print(
                        f"\n[自动关机] 系统已空闲 {idle_sec / 60:.1f} 分钟，"
                        f"超过设定的 {self.idle_shutdown_minutes} 分钟阈值，正在关闭服务...",
                        flush=True,
                    )
                    os._exit(0)

        th = threading.Thread(target=_idle_watchdog, daemon=True, name="idle-watchdog")
        th.start()

    def get_current_project(self) -> Optional[ProjectInfo]:
        if self.active_project:
            try:
                self.active_project = self.project_mgr.get_project_info(self.active_project.name)
            except Exception:
                pass
        return self.active_project

    def switch_project(self, name: str) -> ProjectInfo:
        proj = self.project_mgr.get_project_info(name)
        self.active_project = proj
        self.current_cfg = ProjectManager.apply_project_to_config(self.current_cfg, proj)
        return proj

    def create_project(self, name: Optional[str]) -> ProjectInfo:
        proj = self.project_mgr.create_project(name=name)
        self.active_project = proj
        self.current_cfg = ProjectManager.apply_project_to_config(self.current_cfg, proj)
        return proj

    def get_excel_path(self) -> Path:
        proj = self.get_current_project()
        return proj.excel_path if proj else (Path(self.current_cfg.paths.data_dir) / "list.xlsx")

    def get_folder_map(self) -> Dict[str, Path]:
        proj = self.get_current_project()
        return {
            "input_videos": proj.input_dir if proj else Path(self.current_cfg.paths.input_dir),
            "output_videos": proj.output_dir if proj else Path(self.current_cfg.paths.output_dir),
            "review": proj.review_dir if proj else Path(self.current_cfg.paths.review_dir),
            "logs": proj.logs_dir if proj else Path(self.current_cfg.paths.logs_dir),
        }

    def append_log(self, msg: str) -> None:
        timestamp = time.strftime("%H:%M:%S")
        logs: List[str] = self.batch_state["logs"]  # type: ignore[assignment]
        logs.append(f"[{timestamp}] {msg}")
        if len(logs) > 200:
            self.batch_state["logs"] = logs[-200:]

    def resolve_media_path(self, raw_path: Optional[str]) -> Optional[Path]:
        """多层智能物理文件解析器，支持绝对路径、相对路径、已重命名归档检索与子目录深搜"""
        if not raw_path:
            return None

        clean_str = str(raw_path).strip().strip('"').strip("'")
        p = Path(clean_str)

        # 1. 尝试直接绝对路径或相对工作目录解析
        if p.is_absolute() and p.exists() and p.is_file():
            return p.resolve()

        cwd_p = (Path.cwd() / p).resolve()
        if cwd_p.exists() and cwd_p.is_file():
            return cwd_p

        filename = p.name
        proj = self.get_current_project()

        # 2. 候选目录定位 (review, output_videos, input_videos)
        search_dirs: List[Path] = []
        if proj:
            search_dirs.extend([
                proj.review_dir,
                proj.output_dir,
                proj.input_dir,
                proj.path,
            ])
        search_dirs.extend([
            Path(self.current_cfg.paths.review_dir),
            Path(self.current_cfg.paths.output_dir),
            Path(self.current_cfg.paths.input_dir),
            Path("review"),
            Path("output_videos"),
            Path("input_videos"),
        ])

        for sdir in search_dirs:
            if sdir.exists():
                candidate = (sdir / filename).resolve()
                if candidate.exists() and candidate.is_file():
                    return candidate

        # 3. 尝试从数据库记录查找重命名后的物理映射 (final_filepath)
        try:
            db = TaskDatabase(self.current_cfg.database.db_path)
            tasks = db.get_all_tasks()
            for t in tasks:
                orig_name = Path(t["file_path"]).name
                final_name = Path(t["final_filepath"]).name if t.get("final_filepath") else ""
                if filename in (orig_name, final_name):
                    for key in ("final_filepath", "file_path"):
                        val = t.get(key)
                        if val:
                            fp = (Path.cwd() / val).resolve()
                            if fp.exists() and fp.is_file():
                                return fp
        except Exception:
            pass

        # 4. 尝试在当前项目目录树内深搜
        if proj and proj.path.exists():
            for found in proj.path.rglob(filename):
                if found.is_file():
                    return found.resolve()

        return None
