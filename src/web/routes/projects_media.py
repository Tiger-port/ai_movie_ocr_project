import datetime
import mimetypes
import os
import shutil
import threading
from pathlib import Path
from typing import List

import cv2
import numpy as np
from flask import Blueprint, Response, abort, jsonify, request, send_file

from ...identity.matcher import MatchStatus
from ...pipeline.processor import BatchVideoProcessor
from . import get_state

projects_media_bp = Blueprint("projects_media", __name__)


# ---------------- 项目管理 API ----------------

@projects_media_bp.route("/api/projects", methods=["GET"])
def api_list_projects():
    state = get_state()
    projects = state.project_mgr.list_projects()
    cur = state.get_current_project()
    return jsonify({
        "projects": [
            {
                "name": p.name,
                "created_at": p.created_at,
                "video_count": p.video_count,
                "excel_records_count": p.excel_records_count,
                "is_active": bool(cur and cur.name == p.name),
            }
            for p in projects
        ]
    })


@projects_media_bp.route("/api/projects/switch", methods=["POST"])
def api_switch_project():
    state = get_state()
    data = request.json or {}
    name = data.get("name")
    if not name:
        return jsonify({"success": False, "error": "项目名称不能为空"}), 400

    try:
        proj = state.switch_project(name)
        return jsonify({"success": True, "project": proj.name})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400


@projects_media_bp.route("/api/projects/create", methods=["POST"])
def api_create_project():
    state = get_state()
    data = request.json or {}
    name = data.get("name")
    try:
        proj = state.create_project(name=name)
        return jsonify({"success": True, "project": proj.name})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 400


# ---------------- 媒体文件导入、格式转换与点播 API ----------------

@projects_media_bp.route("/api/media/import-files", methods=["POST"])
def api_media_import_files():
    """直接上传并导入一个或多个媒体文件/文件夹至待处理目录"""
    state = get_state()
    if "files" not in request.files:
        return jsonify({"success": False, "error": "未收到上传文件"}), 400

    files = request.files.getlist("files")
    if not files:
        return jsonify({"success": False, "error": "上传文件列表为空"}), 400

    target_dir = Path(state.current_cfg.paths.input_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    imported_count = 0
    for f in files:
        if not f.filename:
            continue
        orig_name = Path(f.filename).name
        ext = Path(orig_name).suffix.lower()
        if ext not in BatchVideoProcessor.SUPPORTED_EXTENSIONS:
            continue

        save_dest = target_dir / orig_name
        if save_dest.exists():
            stem = Path(orig_name).stem
            c = 1
            while save_dest.exists():
                save_dest = target_dir / f"{stem}_{c}{ext}"
                c += 1

        f.save(str(save_dest))
        imported_count += 1

    return jsonify({
        "success": True,
        "imported_count": imported_count,
        "target_dir": str(target_dir),
    })


@projects_media_bp.route("/api/media/import-local-path", methods=["POST"])
def api_media_import_local_path():
    """通过本地文件或文件夹绝对路径直接扫描导入"""
    state = get_state()
    data = request.json or {}
    raw_path = str(data.get("path", "")).strip().strip('"').strip("'")
    if not raw_path:
        return jsonify({"success": False, "error": "本地路径不能为空"}), 400

    src_p = Path(raw_path)
    if not src_p.exists():
        return jsonify({"success": False, "error": f"指定的本地路径不存在: {raw_path}"}), 404

    target_dir = Path(state.current_cfg.paths.input_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    candidate_files: List[Path] = []
    if src_p.is_file():
        if src_p.suffix.lower() in BatchVideoProcessor.SUPPORTED_EXTENSIONS:
            candidate_files.append(src_p)
    elif src_p.is_dir():
        for root, _, fnames in os.walk(src_p):
            for fn in fnames:
                fp = Path(root) / fn
                if fp.suffix.lower() in BatchVideoProcessor.SUPPORTED_EXTENSIONS:
                    candidate_files.append(fp)

    if not candidate_files:
        return jsonify({"success": False, "error": "未在指定路径发现支持的媒体文件 (.MOV, .mp4, .png, .jpg 等)"}), 400

    imported_count = 0
    for cf in candidate_files:
        dest = target_dir / cf.name
        if dest.resolve() == cf.resolve():
            continue
        if dest.exists():
            stem = cf.stem
            ext = cf.suffix
            c = 1
            while dest.exists():
                dest = target_dir / f"{stem}_{c}{ext}"
                c += 1

        shutil.copy2(cf, dest)
        imported_count += 1

    return jsonify({
        "success": True,
        "imported_count": imported_count,
        "target_dir": str(target_dir),
    })


@projects_media_bp.route("/api/media/convert", methods=["POST"])
def api_media_convert():
    """媒体格式本地转换引擎：图片统一转 JPG，视频统一转 MP4"""
    state = get_state()
    data = request.json or {}
    target_type = data.get("target_type", "image")

    in_dir = Path(state.current_cfg.paths.input_dir)
    if not in_dir.exists():
        return jsonify({"success": False, "error": "待处理输入目录不存在"}), 404

    converted_count = 0
    converted_details = []

    try:
        if target_type == "image":
            for f in in_dir.iterdir():
                if not f.is_file():
                    continue
                ext = f.suffix.lower()
                if ext in BatchVideoProcessor.IMAGE_EXTENSIONS and ext not in (".jpg", ".jpeg"):
                    img = cv2.imdecode(np.fromfile(str(f), dtype=np.uint8), cv2.IMREAD_COLOR)
                    if img is not None:
                        new_path = f.with_suffix(".jpg")
                        if new_path.exists():
                            new_path = in_dir / f"{f.stem}_converted.jpg"

                        success, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 95])
                        if success:
                            buf.tofile(str(new_path))
                            converted_count += 1
                            converted_details.append(f"{f.name} -> {new_path.name}")
                            try:
                                f.unlink()
                            except Exception:
                                pass

        elif target_type == "video":
            for f in in_dir.iterdir():
                if not f.is_file():
                    continue
                ext = f.suffix.lower()
                if ext in BatchVideoProcessor.VIDEO_EXTENSIONS and ext != ".mp4":
                    cap = cv2.VideoCapture(str(f.resolve()))
                    if not cap.isOpened():
                        continue

                    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
                    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
                    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
                    if w <= 0 or h <= 0:
                        cap.release()
                        continue

                    new_path = f.with_suffix(".mp4")
                    if new_path.exists():
                        new_path = in_dir / f"{f.stem}_converted.mp4"

                    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
                    writer = cv2.VideoWriter(str(new_path.resolve()), fourcc, fps, (w, h))

                    frame_written = 0
                    while True:
                        ret, frame = cap.read()
                        if not ret or frame is None:
                            break
                        writer.write(frame)
                        frame_written += 1

                    cap.release()
                    writer.release()

                    if frame_written > 0:
                        converted_count += 1
                        converted_details.append(f"{f.name} -> {new_path.name}")
                        try:
                            f.unlink()
                        except Exception:
                            pass

        return jsonify({
            "success": True,
            "converted_count": converted_count,
            "details": converted_details,
        })
    except Exception as e:
        return jsonify({"success": False, "error": f"转码异常: {str(e)}"}), 500


@projects_media_bp.route("/api/media/stream", methods=["GET"])
def api_media_stream():
    """流媒体/照片统一安全点播，支持 HTTP 206 Partial Content"""
    state = get_state()
    raw_path = request.args.get("path")
    if not raw_path:
        abort(400, "缺少媒体路径参数")

    resolved_path = state.resolve_media_path(raw_path)
    if not resolved_path or not resolved_path.exists():
        abort(404, f"文件未找到: {Path(raw_path).name}")

    ext = resolved_path.suffix.lower()
    mime_map = {
        ".mov": "video/mp4",
        ".mp4": "video/mp4",
        ".avi": "video/x-msvideo",
        ".mkv": "video/x-matroska",
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".bmp": "image/bmp",
        ".csv": "text/csv; charset=utf-8",
    }
    mime_type = mime_map.get(ext)
    if not mime_type:
        mime_type, _ = mimetypes.guess_type(str(resolved_path))
    if not mime_type:
        mime_type = "application/octet-stream"

    return send_file(
        resolved_path.resolve(),
        mimetype=mime_type,
        as_attachment=False,
        conditional=True,
    )


@projects_media_bp.route("/api/media/frame", methods=["GET"])
def api_media_frame():
    """提取视频或图像的关键帧静态画面 (JPEG 格式)"""
    state = get_state()
    raw_path = request.args.get("path")
    if not raw_path:
        abort(400, "缺少媒体路径参数")

    resolved_path = state.resolve_media_path(raw_path)
    if not resolved_path or not resolved_path.exists():
        abort(404, f"文件未找到: {Path(raw_path).name}")

    ext = resolved_path.suffix.lower()
    if ext in BatchVideoProcessor.IMAGE_EXTENSIONS:
        return send_file(resolved_path.resolve(), mimetype=f"image/{ext.lstrip('.')}")

    try:
        cap = cv2.VideoCapture(str(resolved_path.resolve()))
        if not cap.isOpened():
            abort(500, "无法打开视频文件")

        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        fps = cap.get(cv2.CAP_PROP_FPS) or 25.0

        pos = request.args.get("pos", type=float)
        frame_idx = request.args.get("frame", type=int)

        if frame_idx is not None:
            target_frame = max(0, min(frame_idx, total_frames - 1))
        elif pos is not None:
            pos = max(0.0, min(1.0, pos))
            target_frame = int(pos * max(0, total_frames - 1))
        else:
            target_frame = min(int(fps * 0.8), max(0, total_frames - 1))

        cap.set(cv2.CAP_PROP_POS_FRAMES, target_frame)
        ret, frame = cap.read()
        if not ret or frame is None:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ret, frame = cap.read()
        cap.release()

        if not ret or frame is None:
            abort(500, "未能从视频截取到画面")

        success, buffer = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
        if not success:
            abort(500, "编码画面失败")

        resp = Response(buffer.tobytes(), mimetype="image/jpeg")
        resp.headers["X-Total-Frames"] = str(total_frames)
        resp.headers["X-Current-Frame"] = str(target_frame)
        resp.headers["X-FPS"] = str(fps)
        return resp
    except Exception as e:
        abort(500, f"截取画面异常: {str(e)}")


# ---------------- 项目文件管理系统 API ----------------

@projects_media_bp.route("/api/files/list", methods=["GET"])
def api_files_list():
    """列出指定目录下的全部文件"""
    state = get_state()
    folder = request.args.get("folder", "input_videos")
    target_dir = state.get_folder_map().get(folder)
    if not target_dir or not target_dir.exists():
        return jsonify({"success": True, "files": [], "folder_path": str(target_dir or "")})

    files_data = []
    for p in sorted(target_dir.iterdir(), key=lambda x: x.stat().st_mtime if x.is_file() else 0, reverse=True):
        if not p.is_file():
            continue
        st = p.stat()
        ext = p.suffix.lower()
        size_bytes = st.st_size
        if size_bytes < 1024:
            size_str = f"{size_bytes} B"
        elif size_bytes < 1024 * 1024:
            size_str = f"{size_bytes / 1024:.1f} KB"
        else:
            size_str = f"{size_bytes / (1024 * 1024):.2f} MB"

        files_data.append({
            "name": p.name,
            "path": str(p.resolve()).replace("\\", "/"),
            "extension": ext or "无",
            "size_human": size_str,
            "size_bytes": size_bytes,
            "modified_time": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            "is_video": ext in BatchVideoProcessor.VIDEO_EXTENSIONS,
            "is_image": ext in BatchVideoProcessor.IMAGE_EXTENSIONS,
        })

    return jsonify({
        "success": True,
        "folder": folder,
        "folder_path": str(target_dir.resolve()),
        "files": files_data,
    })


@projects_media_bp.route("/api/files/upload", methods=["POST"])
def api_files_upload():
    """向指定项目子目录上传文件"""
    state = get_state()
    folder = request.form.get("folder", "input_videos")
    target_dir = state.get_folder_map().get(folder)
    if not target_dir:
        return jsonify({"success": False, "error": "未知目标目录"}), 400

    target_dir.mkdir(parents=True, exist_ok=True)
    uploaded = 0
    for f in request.files.getlist("files"):
        if not f.filename:
            continue
        dest = target_dir / Path(f.filename).name
        f.save(str(dest))
        uploaded += 1

    return jsonify({"success": True, "uploaded_count": uploaded})


@projects_media_bp.route("/api/files/delete", methods=["POST"])
def api_files_delete():
    """删除项目内的指定文件"""
    state = get_state()
    data = request.json or {}
    p_str = data.get("path")
    if not p_str:
        return jsonify({"success": False, "error": "缺少文件路径"}), 400

    target_path = state.resolve_media_path(p_str)
    if not target_path or not target_path.exists():
        return jsonify({"success": False, "error": "文件不存在"}), 404

    try:
        target_path.unlink()
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500


# ---------------- 批处理任务调度 API ----------------

@projects_media_bp.route("/api/batch/start", methods=["POST"])
def api_batch_start():
    state = get_state()
    with state.batch_lock:
        if state.batch_state["running"]:
            return jsonify({"success": False, "error": "批处理任务正在运行中"}), 400

        state.batch_state["running"] = True
        state.batch_state["stopped"] = False
        state.batch_state["logs"] = []
        state.batch_state["progress"] = 0
        state.batch_state["total"] = 0
        state.batch_state["success_count"] = 0
        state.batch_state["review_count"] = 0
        state.batch_state["failed_count"] = 0

    resume = request.json.get("resume", True) if request.json else True

    def run_worker():
        try:
            proj = state.get_current_project()
            state.append_log(f"批处理任务启动 (项目: {proj.name if proj else '默认'})")
            excel_file = state.get_excel_path()
            processor = BatchVideoProcessor(state.current_cfg, excel_path=excel_file)

            in_dir = Path(state.current_cfg.paths.input_dir)
            files = [
                p for p in in_dir.iterdir()
                if p.is_file() and p.suffix.lower() in BatchVideoProcessor.SUPPORTED_EXTENSIONS
            ]

            state.batch_state["total"] = len(files)
            state.append_log(f"发现待处理媒体文件共 {len(files)} 个 (视频/照片)")

            for idx, f_path in enumerate(files, 1):
                if state.batch_state["stopped"]:
                    state.append_log("用户手动终止任务。")
                    break

                state.batch_state["current_file"] = f_path.name
                state.batch_state["progress"] = idx
                state.append_log(f"[{idx}/{len(files)}] 处理中: {f_path.name}")

                res = processor.process_single_file(f_path, resume=resume)
                st = res.get("status")
                if st == MatchStatus.SUCCESS.value:
                    state.batch_state["success_count"] = int(state.batch_state["success_count"]) + 1  # type: ignore[arg-type]
                    state.append_log(f"  ✓ 成功: {f_path.name} -> {res.get('final_filename')}")
                elif st == MatchStatus.REVIEW.value:
                    state.batch_state["review_count"] = int(state.batch_state["review_count"]) + 1  # type: ignore[arg-type]
                    state.append_log(f"  ⚠ 待复核: {f_path.name} ({res.get('reason')})")
                else:
                    state.batch_state["failed_count"] = int(state.batch_state["failed_count"]) + 1  # type: ignore[arg-type]
                    state.append_log(f"  ✗ 失败: {f_path.name} ({res.get('reason')})")

            state.append_log("批处理全部完成！")
        except Exception as e:
            state.append_log(f"批处理严重异常: {str(e)}")
        finally:
            state.batch_state["running"] = False
            state.batch_state["current_file"] = ""

    th = threading.Thread(target=run_worker, daemon=True)
    th.start()
    return jsonify({"success": True})


@projects_media_bp.route("/api/batch/stop", methods=["POST"])
def api_batch_stop():
    state = get_state()
    state.batch_state["stopped"] = True
    return jsonify({"success": True})


@projects_media_bp.route("/api/batch/status", methods=["GET"])
def api_batch_status():
    state = get_state()
    return jsonify(state.batch_state)
