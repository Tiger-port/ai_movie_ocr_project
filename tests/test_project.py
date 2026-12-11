from pathlib import Path
import openpyxl
import pytest
from src.config.settings import AppConfig
from src.project.manager import ProjectManager


def test_project_manager_creation_and_apply(tmp_path: Path):
    base_dir = tmp_path / "project"
    pm = ProjectManager(base_dir=base_dir)

    # 创建一个新项目
    proj = pm.create_project(name="20260916_批次A")

    assert proj.path.exists()
    assert proj.input_dir.exists()
    assert proj.output_dir.exists()
    assert proj.review_dir.exists()
    assert proj.data_dir.exists()
    assert proj.logs_dir.exists()
    assert proj.cache_dir.exists()
    assert proj.excel_path.exists()

    # 验证自动生成的 list.xlsx 具备标准三列表头
    wb = openpyxl.load_workbook(proj.excel_path)
    ws = wb.active
    headers = [cell.value for cell in ws[1]]
    assert "序号" in headers
    assert "姓名" in headers
    assert "身份证号" in headers
    wb.close()

    # 验证列表列举
    projects = pm.list_projects()
    assert len(projects) == 1
    assert projects[0].name == "20260916_批次A"

    # 验证配置挂载
    cfg = AppConfig()
    cfg = ProjectManager.apply_project_to_config(cfg, proj)
    assert cfg.paths.input_dir == str(proj.input_dir)
    assert cfg.paths.output_dir == str(proj.output_dir)
    assert cfg.paths.data_dir == str(proj.data_dir)
    assert "task_cache.db" in cfg.database.db_path

