from pathlib import Path
import pytest
from src.tui.app import TerminalApp


def test_terminal_app_init_and_config(tmp_path: Path):
    cfg_file = tmp_path / "test_config.yaml"
    app = TerminalApp(config_path=str(cfg_file))
    assert app.mode == "标准"
    assert app.cfg is not None

    # 测试修改模式
    app.mode = "高精度"
    app.cfg.video.scan_interval = 1.0
    app.cfg.video.fine_interval = 0.15
    app.save_config()

    assert cfg_file.exists()

    # 重新加载验证持久化
    reloaded = TerminalApp(config_path=str(cfg_file))
    assert reloaded.cfg.video.scan_interval == 1.0
    assert reloaded.cfg.video.fine_interval == 0.15

