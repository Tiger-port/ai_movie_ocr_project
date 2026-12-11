import os
from pathlib import Path

from flask import Flask

from .routes.evidence import evidence_bp
from .routes.pages import pages_bp
from .routes.projects_media import projects_media_bp
from .routes.results_system import results_system_bp
from .routes.review_roster import review_roster_bp
from .state import WebAppState


def create_app(
    config_path: str = "config.yaml",
    projects_root: str = "project",
    enable_watchdog: bool = True,
) -> Flask:
    """Flask 应用工厂：初始化共享状态并注册模块化 Blueprint"""
    base_dir = Path(__file__).parent
    app = Flask(
        __name__,
        template_folder=str(base_dir / "templates"),
        static_folder=str(base_dir / "static"),
    )
    app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY") or os.urandom(24).hex()

    state = WebAppState(config_path=config_path, projects_root=projects_root)
    app.extensions["web_state"] = state

    if enable_watchdog:
        state.start_idle_watchdog()

    # 注册各业务 Blueprint
    app.register_blueprint(pages_bp)
    app.register_blueprint(projects_media_bp)
    app.register_blueprint(review_roster_bp)
    app.register_blueprint(results_system_bp)
    app.register_blueprint(evidence_bp)

    @app.after_request
    def _update_last_activity(response):
        state.touch_activity()
        return response

    return app
