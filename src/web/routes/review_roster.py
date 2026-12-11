import io
from pathlib import Path
from typing import Dict, List, Tuple

import openpyxl
import pandas as pd
from flask import Blueprint, jsonify, request, send_file

from ...database.sqlite import TaskDatabase
from ...file_ops.renamer import VideoRenamer
from ...identity.excel_loader import ExcelRosterLoader
from ...identity.matcher import MatchStatus
from ...identity.validator import IDCardValidator
from ...pipeline.processor import BatchVideoProcessor
from ...utils.logger import ResultCSVLogger
from . import get_state

review_roster_bp = Blueprint("review_roster", __name__)


# ---------------- 分屏复核工作台 API ----------------

@review_roster_bp.route("/api/review/items", methods=["GET"])
def api_review_items():
    """获取需要复核或查看的任务列表"""
    state = get_state()
    db = TaskDatabase(state.current_cfg.database.db_path)
    status_filter = request.args.get("status", "ALL")

    if status_filter == "REVIEW":
        records = db.get_review_tasks()
    elif status_filter == "SUCCESS":
        records = db.get_tasks_by_status(MatchStatus.SUCCESS.value)
    else:
        records = db.get_all_tasks()

    items = []
    for r in records:
        p = Path(r["file_path"])
        ext = p.suffix.lower()
        actual_path = (
            state.resolve_media_path(r.get("final_filepath"))
            or state.resolve_media_path(r.get("file_path"))
            or state.resolve_media_path(p.name)
        )
        clean_filepath = (str(actual_path.resolve()) if actual_path else r["file_path"]).replace("\\", "/")

        items.append({
            "hash": r["file_hash"],
            "filename": p.name,
            "file_path": clean_filepath,
            "file_exists": actual_path is not None and actual_path.exists(),
            "status": r["status"],
            "matched_name": r.get("matched_name") or "",
            "matched_id": r.get("matched_id") or "",
            "masked_id": IDCardValidator.mask_id(r.get("matched_id") or "") if r.get("matched_id") else "",
            "matched_index": r.get("matched_index") or "",
            "confidence_score": r.get("confidence_score") or 0.0,
            "confidence_level": r.get("confidence_level") or "low",
            "final_filepath": (r.get("final_filepath") or "").replace("\\", "/"),
            "final_filename": Path(r["final_filepath"]).name if r.get("final_filepath") else "",
            "error_message": r.get("error_message") or "",
            "updated_at": r.get("updated_at") or "",
            "is_image": ext in BatchVideoProcessor.IMAGE_EXTENSIONS,
            "is_video": ext in BatchVideoProcessor.VIDEO_EXTENSIONS,
            "extension": ext,
        })

    return jsonify({"items": items})


@review_roster_bp.route("/api/review/resolve", methods=["POST"])
def api_review_resolve():
    """人工干预重命名与人员对齐，将待复核文件归档至 output_videos/"""
    state = get_state()
    data = request.json or {}
    file_hash = data.get("hash")
    target_name = data.get("name")
    target_id = data.get("id_number")
    target_index = data.get("index")

    if not file_hash or not target_name:
        return jsonify({"success": False, "error": "参数不完整"}), 400

    db = TaskDatabase(state.current_cfg.database.db_path)
    task = db.get_task(file_hash)
    if not task:
        return jsonify({"success": False, "error": "未找到指定任务"}), 404

    src_path = (
        state.resolve_media_path(task.get("final_filepath"))
        or state.resolve_media_path(task.get("file_path"))
        or state.resolve_media_path(Path(task["file_path"]).name)
    )
    if not src_path or not src_path.exists():
        return jsonify({"success": False, "error": f"物理源文件已丢失: {Path(task['file_path']).name}"}), 404

    renamer = VideoRenamer(
        template=state.current_cfg.output.filename_template,
        index_digits=state.current_cfg.output.index_digits,
        id_tail_digits=state.current_cfg.output.id_tail_digits,
        conflict_suffix_format=state.current_cfg.output.conflict_suffix_format,
        copy_mode=state.current_cfg.output.copy_mode,
    )

    try:
        final_path = renamer.process_file(
            src_path=src_path,
            target_dir=state.current_cfg.paths.output_dir,
            index=str(target_index or ""),
            name=target_name,
            id_number=target_id or "",
        )

        db.save_task(
            file_hash=file_hash,
            file_path=str(src_path),
            file_size=task["file_size"],
            mtime=task["mtime"],
            status=MatchStatus.SUCCESS.value,
            matched_index=str(target_index or ""),
            matched_name=target_name,
            matched_id=target_id or "",
            confidence_score=1.0,
            confidence_level="high",
            final_filepath=str(final_path),
            error_message=None,
        )

        csv_path = Path(state.current_cfg.paths.logs_dir) / "results.csv"
        csv_logger = ResultCSVLogger(csv_path, mask_id=state.current_cfg.privacy.mask_id_in_csv)
        csv_logger.log_result(
            raw_filename=src_path.name,
            name=target_name,
            id_number=target_id,
            excel_index=str(target_index or ""),
            ocr_confidence=1.0,
            final_confidence="high",
            status=MatchStatus.SUCCESS.value,
            reason="人工分屏复核手动重命名并归档",
            final_filename=final_path.name,
        )

        return jsonify({
            "success": True,
            "final_filename": final_path.name,
            "final_filepath": str(final_path),
        })
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


# ---------------- Excel 名单管理与缺失人员 API ----------------

@review_roster_bp.route("/api/roster", methods=["GET"])
def api_get_roster():
    state = get_state()
    excel_path = state.get_excel_path()
    if not excel_path.exists():
        return jsonify({
            "records": [],
            "path": str(excel_path),
            "total": 0,
            "matched_count": 0,
            "missing_count": 0,
        })

    loader = ExcelRosterLoader(excel_path)
    records = loader.load()

    db = TaskDatabase(state.current_cfg.database.db_path)
    success_tasks = db.get_tasks_by_status(MatchStatus.SUCCESS.value)
    matched_ids = {t["matched_id"].strip().upper() for t in success_tasks if t.get("matched_id")}
    matched_names = {t["matched_name"].strip() for t in success_tasks if t.get("matched_name")}

    data = []
    matched_count = 0
    for r in records:
        is_valid, _ = IDCardValidator.validate(r.id_number)
        rid = r.id_number.strip().upper() if r.id_number else ""
        rname = r.name.strip() if r.name else ""
        is_matched = bool((rid and rid in matched_ids) or (rname and rname in matched_names))
        if is_matched:
            matched_count += 1
        data.append({
            "index": r.index,
            "name": r.name,
            "id_number": r.id_number,
            "masked_id": IDCardValidator.mask_id(r.id_number),
            "is_valid": is_valid,
            "is_matched": is_matched,
            "province": IDCardValidator.get_province_name(r.id_number) or "未知",
            "gender": IDCardValidator.get_gender(r.id_number) or "未知",
            "birth_date": IDCardValidator.get_birth_date_formatted(r.id_number) or "未知",
        })
    return jsonify({
        "records": data,
        "path": str(excel_path),
        "total": len(data),
        "matched_count": matched_count,
        "missing_count": len(data) - matched_count,
    })


@review_roster_bp.route("/api/roster/add", methods=["POST"])
def api_roster_add():
    state = get_state()
    data = request.json or {}
    idx = str(data.get("index", "")).strip()
    name = str(data.get("name", "")).strip()
    id_num = str(data.get("id_number", "")).strip().upper()

    if not name or not id_num:
        return jsonify({"success": False, "error": "姓名和身份证号不能为空"}), 400

    excel_path = state.get_excel_path()
    try:
        excel_path.parent.mkdir(parents=True, exist_ok=True)
        if not excel_path.exists():
            df = pd.DataFrame(columns=["序号", "姓名", "身份证号"])
        else:
            df = pd.read_excel(excel_path, dtype=str)

        new_row = {"序号": idx or str(len(df) + 1), "姓名": name, "身份证号": id_num}
        df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)
        df.to_excel(excel_path, index=False)
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


@review_roster_bp.route("/api/roster/upload", methods=["POST"])
def api_roster_upload():
    state = get_state()
    if "file" not in request.files:
        return jsonify({"success": False, "error": "未包含上传文件"}), 400
    file = request.files["file"]
    if not file.filename:
        return jsonify({"success": False, "error": "文件名为空"}), 400

    excel_path = state.get_excel_path()
    excel_path.parent.mkdir(parents=True, exist_ok=True)
    file.save(str(excel_path))
    return jsonify({"success": True})


def _get_missing_people() -> Tuple[List[Dict[str, object]], Path]:
    """对比 Excel 名单与数据库中已成功匹配的记录，返回未出现人员列表"""
    state = get_state()
    excel_path = state.get_excel_path()
    if not excel_path.exists():
        return [], excel_path

    loader = ExcelRosterLoader(excel_path)
    records = loader.load()

    db = TaskDatabase(state.current_cfg.database.db_path)
    success_tasks = db.get_tasks_by_status(MatchStatus.SUCCESS.value)

    matched_ids = set()
    matched_names = set()
    for t in success_tasks:
        if t.get("matched_id"):
            matched_ids.add(t["matched_id"].strip().upper())
        if t.get("matched_name"):
            matched_names.add(t["matched_name"].strip())

    missing: List[Dict[str, object]] = []
    for r in records:
        rid = r.id_number.strip().upper() if r.id_number else ""
        rname = r.name.strip() if r.name else ""
        if rid and rid in matched_ids:
            continue
        if rname and rname in matched_names:
            continue
        missing.append({
            "index": r.index,
            "name": r.name,
            "id_number": r.id_number,
            "row_num": r.row_num,
        })
    return missing, excel_path


@review_roster_bp.route("/api/roster/missing", methods=["GET"])
def api_roster_missing():
    missing, excel_path = _get_missing_people()
    return jsonify({
        "missing": missing,
        "total": len(missing),
        "excel_path": str(excel_path),
    })


@review_roster_bp.route("/api/roster/missing/export", methods=["GET"])
def api_roster_missing_export():
    """一键导出缺失人员名单为 Excel 文件"""
    state = get_state()
    missing, _ = _get_missing_people()
    if not missing:
        return jsonify({"success": False, "error": "没有缺失人员，所有人都已出现！"}), 404

    try:
        buf = io.BytesIO()
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "缺失人员名单"
        ws.append(["序号", "姓名", "身份证号"])
        for m in missing:
            ws.append([m["index"], m["name"], m["id_number"]])
        ws.column_dimensions["A"].width = 10
        ws.column_dimensions["B"].width = 15
        ws.column_dimensions["C"].width = 25
        wb.save(buf)
        buf.seek(0)

        proj = state.get_current_project()
        proj_name = proj.name if proj else "global"
        return send_file(
            buf,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            as_attachment=True,
            download_name=f"缺失人员名单_{proj_name}.xlsx",
        )
    except Exception as e:
        return jsonify({"success": False, "error": f"导出失败: {str(e)}"}), 500
