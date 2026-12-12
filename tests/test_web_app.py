from pathlib import Path
import pytest
import yaml
from src.web.app import create_app
from src.utils.logger import ResultCSVLogger


@pytest.fixture
def client(tmp_path: Path):
    """使用独立临时工作区初始化 Flask 测试客户端，避免依赖本地真实业务数据"""
    cfg_data = {
        "paths": {
            "input_dir": str(tmp_path / "input_videos"),
            "output_dir": str(tmp_path / "output_videos"),
            "review_dir": str(tmp_path / "review"),
            "data_dir": str(tmp_path / "data"),
            "logs_dir": str(tmp_path / "logs"),
            "cache_dir": str(tmp_path / "cache"),
        },
        "database": {
            "db_path": str(tmp_path / "cache" / "task_cache.db"),
        },
    }
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(yaml.safe_dump(cfg_data, allow_unicode=True), encoding="utf-8")

    # 写入一条示例结果以便验证 /api/results 与 /api/results/export
    csv_logger = ResultCSVLogger(tmp_path / "logs" / "results.csv", mask_id=True)
    csv_logger.log_result(
        raw_filename="demo.mp4",
        name="张三",
        id_number="11010119900307002X",
        excel_index="001",
        ocr_confidence=0.95,
        final_confidence="high",
        status="SUCCESS",
        reason="",
        final_filename="001张三002X.mp4",
    )

    app = create_app(
        str(cfg_file),
        projects_root=str(tmp_path / "project"),
        enable_watchdog=False,
    )
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def test_independent_pages_render(client):
    """测试5个独立页面均能正常渲染 (HTTP 200)"""
    # 1. 仪表盘
    r1 = client.get("/")
    assert r1.status_code == 200
    assert "仪表盘与批处理" in r1.get_data(as_text=True)

    # 2. 分屏复核工作台
    r2 = client.get("/review")
    assert r2.status_code == 200
    assert "分屏复核与重命名工作台" in r2.get_data(as_text=True)

    # 3. Excel 名单管理
    r3 = client.get("/roster")
    assert r3.status_code == 200
    assert "Excel 名单管理" in r3.get_data(as_text=True)

    # 4. 报表与日志
    r4 = client.get("/results")
    assert r4.status_code == 200
    assert "结果报表与历史日志" in r4.get_data(as_text=True)

    # 5. 系统设置
    r5 = client.get("/settings")
    assert r5.status_code == 200
    assert "模板与系统设置" in r5.get_data(as_text=True)


def test_api_endpoints(client):
    """测试核心 API 接口返回正确格式"""
    # 获取项目列表
    r_proj = client.get("/api/projects")
    assert r_proj.status_code == 200
    data_proj = r_proj.get_json()
    assert "projects" in data_proj

    # 获取复核清单
    r_rev = client.get("/api/review/items")
    assert r_rev.status_code == 200
    data_rev = r_rev.get_json()
    assert "items" in data_rev

    # 获取名单
    r_roster = client.get("/api/roster")
    assert r_roster.status_code == 200
    data_roster = r_roster.get_json()
    assert "records" in data_roster

    # 获取配置
    r_cfg = client.get("/api/config")
    assert r_cfg.status_code == 200
    data_cfg = r_cfg.get_json()
    assert "template" in data_cfg

    # 更新配置 (验证 AppConfig.to_dict 与 safety_level 持久化)
    r_upd = client.post(
        "/api/config",
        json={"template": "{index}-{name}", "id_tail_digits": 6, "safety_level": "relaxed"},
    )
    assert r_upd.status_code == 200
    assert r_upd.get_json()["success"] is True

    r_cfg2 = client.get("/api/config")
    assert r_cfg2.get_json()["safety_level"] == "relaxed"

    # 环境与依赖体检接口
    r_env = client.get("/api/system/env")
    assert r_env.status_code == 200
    env_data = r_env.get_json()
    assert env_data["success"] is True
    assert "packages" in env_data["report"]
    assert "gpu" in env_data["report"]


def test_media_stream_and_frame_endpoints(client):
    """测试图片/视频流点播与静态关键帧截取接口"""
    # 获取任务列表找到测试文件
    r_rev = client.get("/api/review/items?status=ALL")
    assert r_rev.status_code == 200
    items = r_rev.get_json().get("items", [])
    if items:
        test_item = items[0]
        fpath = test_item["file_path"]

        # 测试媒体流点播
        r_stream = client.get(f"/api/media/stream?path={fpath}")
        assert r_stream.status_code == 200
        assert r_stream.content_type.startswith(("image/", "video/"))

        # 测试关键帧/缩略图提取
        r_frame = client.get(f"/api/media/frame?path={fpath}")
        assert r_frame.status_code == 200
        assert r_frame.content_type.startswith("image/")


def test_results_and_export_endpoints(client):
    """测试 results 报表解析及 CSV 导出功能"""
    r_res = client.get("/api/results")
    assert r_res.status_code == 200
    data = r_res.get_json()
    assert "records" in data
    records = data["records"]
    if records:
        first = records[0]
        # 确保关键中文表头全部存在且正确映射
        assert "原文件名" in first
        assert "状态" in first
        assert "识别姓名" in first

    # 导出测试
    r_exp = client.get("/api/results/export")
    assert r_exp.status_code == 200
    assert "text/csv" in r_exp.content_type
    assert "attachment" in r_exp.headers.get("Content-Disposition", "")


