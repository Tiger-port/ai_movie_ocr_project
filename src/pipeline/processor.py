import os
from pathlib import Path
import time
from typing import List, Optional, Tuple
import cv2
import numpy as np

from ..config.settings import AppConfig
from ..database.sqlite import TaskDatabase
from ..file_ops.renamer import VideoRenamer
from ..identity.excel_loader import ExcelRosterLoader
from ..identity.fusion import MultiFrameFusionEngine
from ..identity.matcher import ExcelClosedSetMatcher, MatchStatus
from ..identity.validator import IDCardValidator
from ..ocr.engine import OCREngine
from ..ocr.parser import IDCardLayoutParser, ParsedIDCardResult
from ..ocr.preprocessor import ImagePreprocessor
from ..utils.benchmark import BenchmarkTracker
from ..utils.hashing import FastFileHasher
from ..utils.logger import ResultCSVLogger, setup_logger
from ..video.sampler import TwoStageVideoSampler


class BatchVideoProcessor:
    """
    批处理流水线核心协调器
    - 支持手机录制视频 (MP4/MOV/HEVC) 与照片图像 (JPG/PNG/WEBP/BMP) 智能自动分流处理
    - 串联抽帧、图像增强、OCR、多帧/单张特征提取、Excel 闭环对齐与重命名流转
    - 严格遵循断点续跑与隐私保护机制
    """

    VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv", ".flv", ".wmv", ".m4v"}
    IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}
    SUPPORTED_EXTENSIONS = VIDEO_EXTENSIONS | IMAGE_EXTENSIONS

    def __init__(self, config: AppConfig, excel_path: Optional[Path] = None):
        self.config = config
        self.logger = setup_logger(log_dir=config.paths.logs_dir)

        # 加载 Excel 名单
        actual_excel_path = excel_path or (Path(config.paths.data_dir) / "list.xlsx")
        self.roster_loader = ExcelRosterLoader(
            excel_path=actual_excel_path,
            index_col=config.matching.excel_index_column,
            name_col=config.matching.excel_name_column,
            id_col=config.matching.excel_id_column,
        )
        self.roster_loader.load()
        self.logger.info(f"成功加载 Excel 名单: 共 {len(self.roster_loader.records)} 条人员记录")

        # 匹配器
        self.matcher = ExcelClosedSetMatcher(
            roster_loader=self.roster_loader,
            high_threshold=config.matching.high_threshold,
            medium_threshold=config.matching.medium_threshold,
            allow_medium_auto=config.matching.allow_medium_auto,
            safety_level=config.matching.safety_level,
        )

        # 数据库与缓存
        self.db = TaskDatabase(config.database.db_path)

        # 重命名引擎
        self.renamer = VideoRenamer(
            template=config.output.filename_template,
            index_digits=config.output.index_digits,
            id_tail_digits=config.output.id_tail_digits,
            conflict_suffix_format=config.output.conflict_suffix_format,
            copy_mode=config.output.copy_mode,
        )

        # CSV 记录器
        csv_path = Path(config.paths.logs_dir) / "results.csv"
        self.csv_logger = ResultCSVLogger(csv_path, mask_id=config.privacy.mask_id_in_csv)

        # OCR 引擎 (单例延迟加载)
        self.ocr_engine = OCREngine.get_instance(
            use_gpu=config.ocr.use_gpu,
            gpu_id=config.ocr.gpu_id,
            gpu_mem=config.ocr.gpu_mem,
            use_angle_cls=config.ocr.use_angle_cls,
        )

        # 基准测试跟踪器
        self.benchmark = BenchmarkTracker()

    def process_single_video(self, video_path: Path, resume: bool = False) -> dict:
        """处理单个视频"""
        start_t = time.time()
        raw_name = video_path.name
        ocr_total_time = 0.0

        try:
            file_hash = FastFileHasher.compute_hash(video_path)
            stat = video_path.stat()

            # 断点续跑检查
            if resume:
                cached = self.db.get_task(file_hash)
                if cached and cached["status"] == MatchStatus.SUCCESS.value:
                    self.logger.info(f"[跳过/已成功] {raw_name} -> {cached['final_filepath']}")
                    return cached

            # 1. 抽帧器初始化
            sampler = TwoStageVideoSampler(
                video_path=video_path,
                scan_interval=self.config.video.scan_interval,
                fine_interval=self.config.video.fine_interval,
                fine_window=self.config.video.fine_window,
                blur_threshold=self.config.video.blur_threshold,
                max_candidate_frames=self.config.video.max_candidate_frames,
            )

            # 视频时长安全过滤 (排除 < 2秒的误按废片)
            if sampler.metadata.duration_sec < 2.0:
                reason = f"视频时长过短({sampler.metadata.duration_sec:.1f}秒)，未包含完整身份证展示"
                self.logger.warning(f"[复核] {raw_name} -> {reason}")
                target_path = self.renamer.dispatch_to_review(video_path, self.config.paths.review_dir)
                self.db.save_task(
                    file_hash=file_hash,
                    file_path=str(video_path),
                    file_size=stat.st_size,
                    mtime=stat.st_mtime,
                    status=MatchStatus.REVIEW.value,
                    confidence_level="low",
                    final_filepath=str(target_path),
                    error_message=reason,
                )
                self.csv_logger.log_result(
                    raw_filename=raw_name,
                    name=None,
                    id_number=None,
                    excel_index=None,
                    ocr_confidence=0.0,
                    final_confidence="low",
                    status=MatchStatus.REVIEW.value,
                    reason=reason,
                    final_filename=target_path.name,
                )
                self.benchmark.record_video(time.time() - start_t, ocr_total_time, MatchStatus.REVIEW.value)
                return {"status": MatchStatus.REVIEW.value, "reason": reason}

            # 现实二代身份证特征鉴定器：结合号码结构/法定标签/固定字段组合，杜绝任意字符长度草率误判
            def candidate_evaluator(frame: np.ndarray) -> Tuple[bool, float, str]:
                ocr_start = time.time()
                items = self.ocr_engine.recognize_robust(frame)
                nonlocal ocr_total_time
                ocr_total_time += (time.time() - ocr_start)
                return IDCardLayoutParser.evaluate_id_card_features(items)

            best_frames = sampler.sample_best_frames(candidate_evaluator=candidate_evaluator)

            if not best_frames:
                reason = "画面未检测到符合国家标准的二代身份证特征或严重模糊"
                self.logger.warning(f"[复核] {raw_name} -> {reason}")
                target_path = self.renamer.dispatch_to_review(video_path, self.config.paths.review_dir)
                self.db.save_task(
                    file_hash=file_hash,
                    file_path=str(video_path),
                    file_size=stat.st_size,
                    mtime=stat.st_mtime,
                    status=MatchStatus.REVIEW.value,
                    confidence_level="low",
                    final_filepath=str(target_path),
                    error_message=reason,
                )
                self.csv_logger.log_result(
                    raw_filename=raw_name,
                    name=None,
                    id_number=None,
                    excel_index=None,
                    ocr_confidence=0.0,
                    final_confidence="low",
                    status=MatchStatus.REVIEW.value,
                    reason=reason,
                    final_filename=target_path.name,
                )
                self.benchmark.record_video(time.time() - start_t, ocr_total_time, MatchStatus.REVIEW.value)
                return {"status": MatchStatus.REVIEW.value, "reason": reason}

            # 2. 对所有优选帧执行多版本融合 OCR（原图/放大/CLAHE/去噪自动合并）
            frame_results = []
            for sf in best_frames:
                ocr_t0 = time.time()
                items = self.ocr_engine.recognize_robust(sf.frame)
                ocr_total_time += (time.time() - ocr_t0)

                parsed = IDCardLayoutParser.parse(items)
                frame_results.append((sf.timestamp, parsed, sf.sharpness))

            # 3. 多帧时域融合表决
            fused = MultiFrameFusionEngine.fuse(frame_results)

            if fused.has_multiple_ids:
                reason = "视频中出现多张不同身份证，无法确定目标人员"
                self.logger.warning(f"[复核] {raw_name} -> {reason}")
                target_path = self.renamer.dispatch_to_review(video_path, self.config.paths.review_dir)
                self.db.save_task(
                    file_hash=file_hash,
                    file_path=str(video_path),
                    file_size=stat.st_size,
                    mtime=stat.st_mtime,
                    status=MatchStatus.REVIEW.value,
                    confidence_level="low",
                    final_filepath=str(target_path),
                    error_message=reason,
                )
                self.csv_logger.log_result(
                    raw_filename=raw_name,
                    name=None,
                    id_number=None,
                    excel_index=None,
                    ocr_confidence=0.0,
                    final_confidence="low",
                    status=MatchStatus.REVIEW.value,
                    reason=reason,
                    final_filename=target_path.name,
                )
                self.benchmark.record_video(time.time() - start_t, ocr_total_time, MatchStatus.REVIEW.value)
                return {"status": MatchStatus.REVIEW.value, "reason": reason}

            # 4. Excel 闭环对齐
            match_res = self.matcher.match(
                ocr_id=fused.consensus_id,
                ocr_name=fused.consensus_name,
                ocr_confidence=fused.overall_confidence,
            )

            # 5. 文件流转与重命名
            final_target_path: Path
            if match_res.status == MatchStatus.SUCCESS:
                final_target_path = self.renamer.process_file(
                    src_path=video_path,
                    target_dir=self.config.paths.output_dir,
                    index=match_res.matched_index or "",
                    name=match_res.matched_name or "",
                    id_number=match_res.matched_id or "",
                )
                masked_id = IDCardValidator.mask_id(match_res.matched_id or "")
                self.logger.info(
                    f"[成功] {raw_name} -> {final_target_path.name} "
                    f"(序号:{match_res.matched_index}, 姓名:{match_res.matched_name}, 身份证:{masked_id})"
                )
            else:
                final_target_path = self.renamer.dispatch_to_review(
                    src_path=video_path,
                    review_dir=self.config.paths.review_dir,
                )
                self.logger.warning(
                    f"[复核] {raw_name} -> {final_target_path.name} (原因: {match_res.reason})"
                )

            # 6. 保存状态与 CSV 日志
            self.db.save_task(
                file_hash=file_hash,
                file_path=str(video_path),
                file_size=stat.st_size,
                mtime=stat.st_mtime,
                status=match_res.status.value,
                matched_index=match_res.matched_index,
                matched_name=match_res.matched_name,
                matched_id=match_res.matched_id,
                confidence_score=match_res.confidence_score,
                confidence_level=match_res.confidence_level,
                final_filepath=str(final_target_path),
                error_message=match_res.reason if match_res.status != MatchStatus.SUCCESS else None,
            )

            self.csv_logger.log_result(
                raw_filename=raw_name,
                name=match_res.matched_name,
                id_number=match_res.matched_id,
                excel_index=match_res.matched_index,
                ocr_confidence=fused.overall_confidence,
                final_confidence=match_res.confidence_level,
                status=match_res.status.value,
                reason=match_res.reason,
                final_filename=final_target_path.name,
            )

            self.benchmark.record_video(time.time() - start_t, ocr_total_time, match_res.status.value)
            return {
                "status": match_res.status.value,
                "final_filename": final_target_path.name,
                "name": match_res.matched_name,
                "reason": match_res.reason,
            }

        except Exception as e:
            err_msg = f"处理异常: {str(e)}"
            self.logger.error(f"[异常失败] {raw_name}: {err_msg}", exc_info=True)
            try:
                target_path = self.renamer.dispatch_to_review(video_path, self.config.paths.review_dir)
            except Exception:
                target_path = Path(self.config.paths.review_dir) / raw_name

            self.csv_logger.log_result(
                raw_filename=raw_name,
                name=None,
                id_number=None,
                excel_index=None,
                ocr_confidence=0.0,
                final_confidence="low",
                status=MatchStatus.FAILED.value,
                reason=err_msg,
                final_filename=target_path.name,
            )
            self.benchmark.record_video(time.time() - start_t, ocr_total_time, MatchStatus.FAILED.value)
            return {"status": MatchStatus.FAILED.value, "reason": err_msg}

    @staticmethod
    def load_image_safe(image_path: Path) -> Optional[np.ndarray]:
        """安全读取图像，自动处理 EXIF 旋转 (手机拍摄) 并兼容 Windows 中文路径"""
        try:
            from PIL import Image, ImageOps
            with Image.open(str(image_path)) as pil_img:
                pil_img = ImageOps.exif_transpose(pil_img)
                img_rgb = np.array(pil_img.convert("RGB"))
                return cv2.cvtColor(img_rgb, cv2.COLOR_RGB2BGR)
        except Exception:
            try:
                data = np.fromfile(str(image_path), dtype=np.uint8)
                return cv2.imdecode(data, cv2.IMREAD_COLOR)
            except Exception:
                return None

    def process_single_image(self, image_path: Path, resume: bool = False) -> dict:
        """处理单张身份证照片/图片 (支持全方向旋转自动纠偏)"""
        start_t = time.time()
        raw_name = image_path.name
        ocr_total_time = 0.0

        try:
            file_hash = FastFileHasher.compute_hash(image_path)
            stat = image_path.stat()

            # 断点续跑检查
            if resume:
                cached = self.db.get_task(file_hash)
                if cached and cached["status"] == MatchStatus.SUCCESS.value:
                    self.logger.info(f"[跳过/已成功] {raw_name} -> {cached['final_filepath']}")
                    return cached

            # 1. 安全加载图像
            img = self.load_image_safe(image_path)
            if img is None or img.size == 0:
                reason = "无法读取图片文件或图片已损坏"
                self.logger.warning(f"[复核] {raw_name} -> {reason}")
                target_path = self.renamer.dispatch_to_review(image_path, self.config.paths.review_dir)
                self.db.save_task(
                    file_hash=file_hash,
                    file_path=str(image_path),
                    file_size=stat.st_size,
                    mtime=stat.st_mtime,
                    status=MatchStatus.REVIEW.value,
                    confidence_level="low",
                    final_filepath=str(target_path),
                    error_message=reason,
                )
                self.csv_logger.log_result(
                    raw_filename=raw_name,
                    name=None,
                    id_number=None,
                    excel_index=None,
                    ocr_confidence=0.0,
                    final_confidence="low",
                    status=MatchStatus.REVIEW.value,
                    reason=reason,
                    final_filename=target_path.name,
                )
                self.benchmark.record_video(time.time() - start_t, ocr_total_time, MatchStatus.REVIEW.value)
                return {"status": MatchStatus.REVIEW.value, "reason": reason}

            # 2. 多版本融合 OCR 识别（原图/放大/CLAHE/去噪自动合并）
            ocr_t0 = time.time()
            items = self.ocr_engine.recognize_robust(img)
            ocr_total_time += (time.time() - ocr_t0)

            parsed = IDCardLayoutParser.parse(items)

            # 旋转容错 fallback (应对手机照片倒置或侧转且无 EXIF 场景)
            if not parsed.is_valid_id:
                for rot in [cv2.ROTATE_90_CLOCKWISE, cv2.ROTATE_180, cv2.ROTATE_90_COUNTERCLOCKWISE]:
                    rot_img = cv2.rotate(img, rot)
                    ocr_t = time.time()
                    rot_items = self.ocr_engine.recognize_robust(rot_img, max_variants=1)
                    ocr_total_time += (time.time() - ocr_t)
                    rot_parsed = IDCardLayoutParser.parse(rot_items)
                    if rot_parsed.is_valid_id or (rot_parsed.id_number and rot_parsed.overall_confidence > parsed.overall_confidence):
                        parsed = rot_parsed
                        break

            # 3. Excel 闭环对齐
            match_res = self.matcher.match(
                ocr_id=parsed.id_number,
                ocr_name=parsed.name,
                ocr_confidence=parsed.overall_confidence,
            )

            # 4. 文件流转与重命名
            final_target_path: Path
            if match_res.status == MatchStatus.SUCCESS:
                final_target_path = self.renamer.process_file(
                    src_path=image_path,
                    target_dir=self.config.paths.output_dir,
                    index=match_res.matched_index or "",
                    name=match_res.matched_name or "",
                    id_number=match_res.matched_id or "",
                )
                masked_id = IDCardValidator.mask_id(match_res.matched_id or "")
                self.logger.info(
                    f"[成功] {raw_name} -> {final_target_path.name} "
                    f"(序号:{match_res.matched_index}, 姓名:{match_res.matched_name}, 身份证:{masked_id})"
                )
            else:
                final_target_path = self.renamer.dispatch_to_review(
                    src_path=image_path,
                    review_dir=self.config.paths.review_dir,
                )
                self.logger.warning(
                    f"[复核] {raw_name} -> {final_target_path.name} (原因: {match_res.reason})"
                )

            # 5. 保存状态与 CSV 日志
            self.db.save_task(
                file_hash=file_hash,
                file_path=str(image_path),
                file_size=stat.st_size,
                mtime=stat.st_mtime,
                status=match_res.status.value,
                matched_index=match_res.matched_index,
                matched_name=match_res.matched_name,
                matched_id=match_res.matched_id,
                confidence_score=match_res.confidence_score,
                confidence_level=match_res.confidence_level,
                final_filepath=str(final_target_path),
                error_message=match_res.reason if match_res.status != MatchStatus.SUCCESS else None,
            )

            self.csv_logger.log_result(
                raw_filename=raw_name,
                name=match_res.matched_name,
                id_number=match_res.matched_id,
                excel_index=match_res.matched_index,
                ocr_confidence=parsed.overall_confidence,
                final_confidence=match_res.confidence_level,
                status=match_res.status.value,
                reason=match_res.reason,
                final_filename=final_target_path.name,
            )

            self.benchmark.record_video(time.time() - start_t, ocr_total_time, match_res.status.value)
            return {
                "status": match_res.status.value,
                "final_filename": final_target_path.name,
                "name": match_res.matched_name,
                "reason": match_res.reason,
            }

        except Exception as e:
            err_msg = f"处理异常: {str(e)}"
            self.logger.error(f"[异常失败] {raw_name}: {err_msg}", exc_info=True)
            try:
                target_path = self.renamer.dispatch_to_review(image_path, self.config.paths.review_dir)
            except Exception:
                target_path = Path(self.config.paths.review_dir) / raw_name

            self.csv_logger.log_result(
                raw_filename=raw_name,
                name=None,
                id_number=None,
                excel_index=None,
                ocr_confidence=0.0,
                final_confidence="low",
                status=MatchStatus.FAILED.value,
                reason=err_msg,
                final_filename=target_path.name,
            )
            self.benchmark.record_video(time.time() - start_t, ocr_total_time, MatchStatus.FAILED.value)
            return {"status": MatchStatus.FAILED.value, "reason": err_msg}

    def process_single_file(self, file_path: Path, resume: bool = False) -> dict:
        """根据文件扩展名自动分流处理单个媒体文件 (支持视频与各类照片图片)"""
        ext = file_path.suffix.lower()
        if ext in self.IMAGE_EXTENSIONS:
            return self.process_single_image(file_path, resume=resume)
        else:
            return self.process_single_video(file_path, resume=resume)

    def process_all(self, input_dir: Optional[Path] = None, resume: bool = False) -> None:
        """扫描输入目录批量处理 (自动兼容视频与各类照片图片)"""
        in_dir = Path(input_dir or self.config.paths.input_dir)
        if not in_dir.exists():
            raise FileNotFoundError(f"输入媒体目录不存在: {in_dir}")

        # 搜寻所有支持的视频与照片文件
        media_files = [
            p for p in in_dir.iterdir()
            if p.is_file() and p.suffix.lower() in self.SUPPORTED_EXTENSIONS
        ]

        total = len(media_files)
        self.logger.info(f"=== 开始批处理任务: 共发现 {total} 个待处理媒体文件 (视频/照片) ===")

        if total == 0:
            self.logger.info("未发现任何待处理媒体文件，退出。")
            return

        for idx, f_path in enumerate(media_files, 1):
            pct = (idx / total) * 100.0
            self.logger.info(f"[{idx}/{total} - {pct:.1f}%] 正在处理: {f_path.name}")
            self.process_single_file(f_path, resume=resume)

        # 打印基准报告
        report = self.benchmark.generate_report()
        self.logger.info("\n" + report)

