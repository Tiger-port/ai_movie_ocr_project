from pathlib import Path
from flask import Blueprint, render_template

from ...database.sqlite import TaskDatabase
from ...identity.excel_loader import ExcelRosterLoader
from ...identity.matcher import MatchStatus
from ...pipeline.processor import BatchVideoProcessor
from . import get_state

pages_bp = Blueprint("pages", __name__)


def _render_common_page(template_name: str, active_page: str, **extra):
    state = get_state()
    return render_template(
        template_name,
        active_page=active_page,
        project=state.get_current_project(),
        projects=state.project_mgr.list_projects(),
        config=state.current_cfg,
        **extra,
    )


@pages_bp.route("/")
def page_dashboard():
    state = get_state()
    db = TaskDatabase(state.current_cfg.database.db_path)
    summary = db.get_summary()

    # 计算真正【待处理】的媒体文件数 (排除已在数据库中成功处理的任务)
    in_dir = Path(state.current_cfg.paths.input_dir)
    pending_count = 0
    if in_dir.exists():
        input_files = [
            p for p in in_dir.iterdir()
            if p.is_file() and p.suffix.lower() in BatchVideoProcessor.SUPPORTED_EXTENSIONS
        ]
        all_tasks = db.get_all_tasks()
        success_names = set()
        for t in all_tasks:
            if t["status"] == MatchStatus.SUCCESS.value:
                success_names.add(Path(t["file_path"]).name)
                if t.get("final_filepath"):
                    success_names.add(Path(t["final_filepath"]).name)
        pending_count = sum(1 for f in input_files if f.name not in success_names)

    roster_count = 0
    proj = state.get_current_project()
    if proj:
        roster_count = proj.excel_records_count
    else:
        excel_path = state.get_excel_path()
        if excel_path.exists():
            try:
                roster_count = len(ExcelRosterLoader(excel_path).load())
            except Exception:
                roster_count = 0

    return _render_common_page(
        "dashboard.html",
        "dashboard",
        summary=summary,
        pending_count=pending_count,
        roster_count=roster_count,
    )


@pages_bp.route("/review")
def page_review():
    return _render_common_page("review.html", "review")


@pages_bp.route("/roster")
def page_roster():
    return _render_common_page("roster.html", "roster")


@pages_bp.route("/results")
def page_results():
    return _render_common_page("results.html", "results")


@pages_bp.route("/files")
def page_files():
    return _render_common_page("files.html", "files")


@pages_bp.route("/settings")
def page_settings():
    return _render_common_page("settings.html", "settings")


@pages_bp.route("/evidence")
def page_evidence():
    return _render_common_page("evidence.html", "evidence")
