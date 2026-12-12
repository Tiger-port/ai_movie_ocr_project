import time
from pathlib import Path
from typing import Optional

import pandas as pd
import yaml
from flask import Blueprint, abort, jsonify, request, send_file

from ...utils.logger import ResultCSVLogger
from . import get_state

results_system_bp = Blueprint("results_system", __name__)


def _find_results_csv() -> Optional[Path]:
    state = get_state()
    proj = state.get_current_project()
    candidates = []
    if proj:
        candidates.append(proj.logs_dir / "results.csv")
    candidates.append(Path(state.current_cfg.paths.logs_dir) / "results.csv")
    candidates.append(Path("logs/results.csv"))

    for c in candidates:
        if c.exists() and c.stat().st_size > 0:
            return c
    return None


# ---------------- 历史报表与日志 API ----------------

@results_system_bp.route("/api/results", methods=["GET"])
def api_get_results():
    state = get_state()
    proj = state.get_current_project()
    csv_file = _find_results_csv()
    if not csv_file:
        return jsonify({"records": [], "project": proj.name if proj else ""})

    try:
        encoding = "utf-8-sig"
        first_line = ""
        try:
            with open(csv_file, "r", encoding="utf-8-sig") as f:
                first_line = f.readline()
        except UnicodeDecodeError:
            encoding = "gbk"
            with open(csv_file, "r", encoding="gbk") as f:
                first_line = f.readline()

        expected_headers = ResultCSVLogger.HEADERS
        has_header = False
        if first_line:
            first_col = first_line.split(",")[0].strip().strip('"').strip("\ufeff")
            if first_col == expected_headers[0]:
                has_header = True

        if has_header:
            df = pd.read_csv(csv_file, dtype=str, encoding=encoding).fillna("")
        else:
            df = pd.read_csv(csv_file, header=None, names=expected_headers, dtype=str, encoding=encoding).fillna("")
            try:
                df.to_csv(csv_file, index=False, encoding="utf-8-sig")
            except Exception:
                pass

        records = df.to_dict(orient="records")
        return jsonify({
            "records": records,
            "project": proj.name if proj else "",
            "total": len(records),
            "csv_path": str(csv_file.resolve()).replace("\\", "/"),
        })
    except Exception as e:
        return jsonify({"records": [], "error": str(e)})


@results_system_bp.route("/api/results/export", methods=["GET"])
def api_results_export():
    state = get_state()
    proj = state.get_current_project()
    csv_file = _find_results_csv()
    if not csv_file:
        abort(404, "未找到结果报表文件")

    proj_name = proj.name if proj else "global"
    return send_file(
        csv_file.resolve(),
        mimetype="text/csv",
        as_attachment=True,
        download_name=f"results_{proj_name}.csv",
    )


@results_system_bp.route("/api/logs/recent", methods=["GET"])
def api_get_recent_logs():
    """获取系统近期运行日志"""
    state = get_state()
    proj = state.get_current_project()
    log_dir = proj.logs_dir if proj else Path(state.current_cfg.paths.logs_dir)
    log_files = sorted(list(log_dir.glob("*.log")), key=lambda x: x.stat().st_mtime, reverse=True)
    if not log_files and Path("logs").exists():
        log_files = sorted(list(Path("logs").glob("*.log")), key=lambda x: x.stat().st_mtime, reverse=True)

    if not log_files:
        return jsonify({"filename": "无", "lines": ["暂无日志记录"]})

    target_log = log_files[0]
    try:
        with open(target_log, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        return jsonify({
            "filename": target_log.name,
            "lines": [line.rstrip() for line in lines[-150:]],
        })
    except Exception as e:
        return jsonify({"filename": target_log.name, "lines": [f"读取日志异常: {str(e)}"]})


# ---------------- 系统配置与空闲监控 API ----------------

@results_system_bp.route("/api/config", methods=["GET"])
def api_get_config():
    cfg = get_state().current_cfg
    return jsonify({
        "template": cfg.output.filename_template,
        "index_digits": cfg.output.index_digits,
        "id_tail_digits": cfg.output.id_tail_digits,
        "copy_mode": cfg.output.copy_mode,
        "use_gpu": cfg.ocr.use_gpu,
        "safety_level": cfg.matching.safety_level,
        "scan_interval": cfg.video.scan_interval,
        "fine_interval": cfg.video.fine_interval,
        "paths": {
            "input_dir": str(cfg.paths.input_dir),
            "output_dir": str(cfg.paths.output_dir),
            "review_dir": str(cfg.paths.review_dir),
            "data_dir": str(cfg.paths.data_dir),
        },
    })


@results_system_bp.route("/api/config", methods=["POST"])
def api_update_config():
    state = get_state()
    cfg = state.current_cfg
    data = request.json or {}
    if "template" in data:
        cfg.output.filename_template = data["template"]
    if "index_digits" in data:
        cfg.output.index_digits = data["index_digits"]
    if "id_tail_digits" in data:
        cfg.output.id_tail_digits = int(data["id_tail_digits"])
    if "copy_mode" in data:
        cfg.output.copy_mode = bool(data["copy_mode"])
    if "use_gpu" in data:
        cfg.ocr.use_gpu = bool(data["use_gpu"])
    if "safety_level" in data and data["safety_level"] in ("strict", "balanced", "relaxed"):
        cfg.matching.safety_level = data["safety_level"]

    try:
        with open(state.cfg_file, "w", encoding="utf-8") as f:
            yaml.safe_dump(cfg.to_dict(), f, allow_unicode=True, default_flow_style=False, sort_keys=False)
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@results_system_bp.route("/api/system/idle", methods=["GET"])
def api_system_idle():
    state = get_state()
    idle_sec = time.time() - state.last_activity_ts
    return jsonify({
        "idle_seconds": round(idle_sec),
        "idle_minutes": round(idle_sec / 60, 1),
        "shutdown_threshold_minutes": state.idle_shutdown_minutes,
        "batch_running": state.batch_state.get("running", False),
        "auto_shutdown_enabled": state.idle_shutdown_minutes > 0,
    })


@results_system_bp.route("/api/system/idle-config", methods=["POST"])
def api_system_idle_config():
    state = get_state()
    data = request.json or {}
    if "minutes" in data:
        state.idle_shutdown_minutes = max(0, int(data["minutes"]))
        state.touch_activity()
        return jsonify({
            "success": True,
            "shutdown_threshold_minutes": state.idle_shutdown_minutes,
            "message": f"空闲关机时间已更新为 {state.idle_shutdown_minutes} 分钟 (0=禁用)",
        })
    return jsonify({"success": False, "error": "缺少 minutes 参数"}), 400


@results_system_bp.route("/api/system/env", methods=["GET"])
def api_system_env():
    """运行环境、NVIDIA GPU/CUDA 与核心依赖实时体检"""
    try:
        import setup_env

        report = setup_env.collect_env_report()
        return jsonify({"success": True, "report": report})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500
