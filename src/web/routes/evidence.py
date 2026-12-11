import datetime
from pathlib import Path

import openpyxl
from flask import Blueprint, jsonify, request

from ...evidence.recognizer import EvidenceRecognitionResult, EvidenceRecognizer
from ...pipeline.processor import BatchVideoProcessor
from . import get_state

evidence_bp = Blueprint("evidence", __name__)


@evidence_bp.route("/api/evidence/columns", methods=["GET"])
def api_evidence_columns():
    """读取 Excel 中已有的存证编号列（日期列）"""
    state = get_state()
    excel_path = state.get_excel_path()
    if not excel_path.exists():
        return jsonify({"columns": [], "excel_path": str(excel_path)})

    try:
        wb = openpyxl.load_workbook(str(excel_path), read_only=True)
        ws = wb.active
        cols = []
        for cell in ws[1]:
            v = str(cell.value).strip() if cell.value else ""
            if v.startswith("存证编号"):
                cols.append(v)
        wb.close()
        return jsonify({"columns": cols, "excel_path": str(excel_path)})
    except Exception as e:
        return jsonify({"columns": [], "error": str(e)})


@evidence_bp.route("/api/evidence/scan", methods=["GET"])
def api_evidence_scan():
    """扫描当前项目输出目录（output_videos）中已重命名的图片文件列表"""
    state = get_state()
    proj = state.get_current_project()
    out_dir = proj.output_dir if proj else Path(state.current_cfg.paths.output_dir)
    if not out_dir.exists():
        return jsonify({"success": False, "error": f"输出目录不存在: {out_dir}"}), 404

    image_exts = BatchVideoProcessor.IMAGE_EXTENSIONS
    images = []
    for f in sorted(out_dir.iterdir()):
        if f.is_file() and f.suffix.lower() in image_exts:
            st = f.stat()
            images.append({
                "name": f.name,
                "path": str(f.resolve()).replace("\\", "/"),
                "size_bytes": st.st_size,
                "modified_time": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            })
    return jsonify({
        "success": True,
        "images": images,
        "total": len(images),
        "output_dir": str(out_dir.resolve()),
    })


@evidence_bp.route("/api/evidence/recognize", methods=["POST"])
def api_evidence_recognize():
    """扫描 output_videos 中已重命名的照片，识别存证编号+时间+单位（带 SQLite 断点缓存）"""
    state = get_state()
    proj = state.get_current_project()
    excel_path = state.get_excel_path()
    out_dir = proj.output_dir if proj else Path(state.current_cfg.paths.output_dir)

    if not out_dir.exists():
        return jsonify({"success": False, "error": f"输出目录不存在: {out_dir}"}), 404

    cache_db = Path(state.current_cfg.database.db_path).parent / "evidence_cache.db"

    try:
        recognizer = EvidenceRecognizer(
            use_gpu=state.current_cfg.ocr.use_gpu,
            cache_db_path=cache_db,
        )
        recognizer.load_roster(excel_path)
    except Exception as e:
        return jsonify({"success": False, "error": f"初始化识别引擎失败: {str(e)}"}), 500

    image_exts = BatchVideoProcessor.IMAGE_EXTENSIONS
    image_files = [
        f for f in sorted(out_dir.iterdir())
        if f.is_file() and f.suffix.lower() in image_exts
    ]

    if not image_files:
        return jsonify({"success": False, "error": "输出目录中没有找到图片文件"}), 400

    force = bool((request.json or {}).get("force", False))
    if force and recognizer._cache_db:
        recognizer._cache_db.execute("DELETE FROM evidence_cache")
        recognizer._cache_db.commit()

    results = []
    cached_count = 0
    ocr_count = 0
    for img_path in image_files:
        try:
            res = recognizer.recognize_file(img_path)
            if res.cached:
                cached_count += 1
            else:
                ocr_count += 1
            results.append({
                "filename": res.filename,
                "evidence_code": res.evidence_code,
                "evidence_time": res.evidence_time,
                "location": res.location,
                "matched_name": res.matched_name,
                "matched_index": res.matched_index,
                "matched_id": res.matched_id,
                "cached": res.cached,
                "error": res.error,
            })
        except Exception as e:
            results.append({
                "filename": img_path.name,
                "evidence_code": None,
                "evidence_time": None,
                "location": None,
                "matched_name": None,
                "matched_index": None,
                "matched_id": None,
                "error": f"识别异常: {str(e)}",
            })

    success_count = sum(1 for r in results if r.get("evidence_code") and r.get("matched_name"))
    return jsonify({
        "success": True,
        "results": results,
        "total": len(results),
        "matched_count": success_count,
        "cached_count": cached_count,
        "ocr_count": ocr_count,
        "output_dir": str(out_dir.resolve()),
    })


@evidence_bp.route("/api/evidence/fill", methods=["POST"])
def api_evidence_fill():
    """将识别结果写入汇总 Excel（每行一人格式）"""
    state = get_state()
    data = request.json or {}
    items = data.get("items", [])

    if not items:
        return jsonify({"success": False, "error": "没有可写入的识别结果"}), 400

    excel_path = state.get_excel_path()
    if not excel_path.exists():
        return jsonify({"success": False, "error": f"Excel文件不存在: {excel_path}"}), 404

    try:
        results = [
            EvidenceRecognitionResult(
                filename=item.get("filename", ""),
                evidence_code=item["evidence_code"],
                evidence_time=item.get("evidence_time"),
                location=item.get("location"),
                matched_name=item.get("matched_name"),
                matched_id=item.get("matched_id"),
                matched_index=item.get("matched_index"),
            )
            for item in items
            if item.get("evidence_code")
        ]

        summary = EvidenceRecognizer.write_results_to_excel(excel_path, results)
        return jsonify({
            "success": True,
            "written": summary["written"],
            "skipped": summary["skipped"],
            "excel_path": summary["excel_path"],
            "details": summary["details"],
        })
    except Exception as e:
        return jsonify({"success": False, "error": f"写入Excel失败: {str(e)}"}), 500


@evidence_bp.route("/api/evidence/list_reference", methods=["GET"])
def api_evidence_list_reference():
    """列出项目 input_videos 目录下所有每日参考表"""
    state = get_state()
    proj = state.get_current_project()
    in_dir = proj.input_dir if proj else Path(state.current_cfg.paths.input_dir)
    if not in_dir.exists():
        return jsonify({"success": True, "files": []})
    files = [
        {"name": f.name, "path": str(f.resolve())}
        for f in sorted(in_dir.glob("*.xlsx"))
        if "水印" in f.name or "存证" in f.name or "当日" in f.name
    ]
    return jsonify({"success": True, "files": files, "input_dir": str(in_dir)})


@evidence_bp.route("/api/evidence/import_reference", methods=["POST"])
def api_evidence_import_reference():
    """写入汇总 Excel（支持用每日参考表校准时间/单位及嵌入缩略图）"""
    state = get_state()
    data = request.json or {}
    items = data.get("items", [])
    if not items:
        return jsonify({"success": False, "error": "没有可写入的识别结果"}), 400

    compare = bool(data.get("compare", False))
    thumb_source = data.get("thumb_source", "none")
    if thumb_source not in ("none", "ref", "output"):
        thumb_source = "none"

    proj = state.get_current_project()
    excel_path = state.get_excel_path()
    in_dir = proj.input_dir if proj else Path(state.current_cfg.paths.input_dir)
    out_dir = proj.output_dir if proj else Path(state.current_cfg.paths.output_dir)
    if not excel_path.exists():
        return jsonify({"success": False, "error": f"Excel文件不存在: {excel_path}"}), 404

    ref_map = {}
    ref_name = ""
    if compare or thumb_source == "ref":
        ref_path = data.get("reference_path")
        if not ref_path:
            cands = [
                f for f in in_dir.glob("*.xlsx")
                if ("水印" in f.name or "当日" in f.name or "存证" in f.name)
            ]
            if not cands:
                return jsonify({"success": False, "error": "未找到每日参考表（当日水印信息*.xlsx）"}), 404
            ref_path = str(cands[-1].resolve())
        try:
            ref_map = EvidenceRecognizer.load_reference_table(ref_path)
            ref_name = Path(ref_path).name
        except Exception as e:
            return jsonify({"success": False, "error": f"读取参考表失败: {str(e)}"}), 500

    results = [
        EvidenceRecognitionResult(
            filename=item.get("filename", ""),
            evidence_code=item["evidence_code"],
            evidence_time=item.get("evidence_time"),
            location=item.get("location"),
            matched_name=item.get("matched_name"),
            matched_id=item.get("matched_id"),
            matched_index=item.get("matched_index"),
        )
        for item in items
        if item.get("evidence_code")
    ]

    try:
        summary = EvidenceRecognizer.write_results_with_reference(
            excel_path,
            results,
            ref_map=ref_map or None,
            thumb_source=thumb_source,
            output_dir=out_dir,
        )
        return jsonify({
            "success": True,
            "written": summary["written"],
            "thumbnails": summary["thumbnails"],
            "skipped": summary["skipped"],
            "resumed": summary.get("resumed", 0),
            "compare": compare,
            "thumb_source": thumb_source,
            "reference": ref_name,
            "matched_ref": len(ref_map),
            "excel_path": summary["excel_path"],
        })
    except Exception as e:
        return jsonify({"success": False, "error": f"写入失败: {str(e)}"}), 500
