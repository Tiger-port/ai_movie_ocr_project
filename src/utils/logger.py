import csv
import datetime
import logging
from pathlib import Path
import sys
from typing import Optional, Union
from ..identity.validator import IDCardValidator


class ResultCSVLogger:
    """
    处理结果 CSV 归档记录器
    - 记录原文件名、识别姓名、身份证号、Excel 序号、置信度、状态与最终文件名
    - 严格遵循隐私保护，默认在 CSV 与控制台实施脱敏掩码
    """

    HEADERS = [
        "原文件名",
        "识别姓名",
        "识别身份证号",
        "Excel序号",
        "OCR置信度",
        "最终置信度",
        "状态",
        "错误原因",
        "最终文件名",
        "处理时间",
    ]

    def __init__(self, csv_path: Union[str, Path], mask_id: bool = True):
        self.csv_path = Path(csv_path)
        self.mask_id = mask_id
        self.csv_path.parent.mkdir(parents=True, exist_ok=True)
        self._ensure_header()

    def _ensure_header(self) -> None:
        if not self.csv_path.exists() or self.csv_path.stat().st_size == 0:
            with open(self.csv_path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(self.HEADERS)

    def log_result(
        self,
        raw_filename: str,
        name: Optional[str],
        id_number: Optional[str],
        excel_index: Optional[str],
        ocr_confidence: float,
        final_confidence: str,
        status: str,
        reason: str,
        final_filename: Optional[str],
    ) -> None:
        display_id = id_number or ""
        if display_id and self.mask_id:
            display_id = IDCardValidator.mask_id(display_id)

        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        row = [
            raw_filename,
            name or "",
            display_id,
            excel_index or "",
            f"{ocr_confidence:.2f}",
            final_confidence,
            status,
            reason,
            final_filename or "",
            now_str,
        ]

        with open(self.csv_path, "a", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(row)


def setup_logger(
    name: str = "VideoOCR",
    log_dir: Optional[Union[str, Path]] = None,
    level: int = logging.INFO,
) -> logging.Logger:
    """初始化控制台与文件日志器"""
    logger = logging.getLogger(name)
    logger.setLevel(level)

    # 避免重复 handler
    if logger.handlers:
        return logger

    formatter = logging.Formatter(
        "[%(asctime)s] [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # 控制台输出
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    # 文件输出
    if log_dir:
        ldir = Path(log_dir)
        ldir.mkdir(parents=True, exist_ok=True)
        today = datetime.datetime.now().strftime("%Y%m%d")
        file_handler = logging.FileHandler(ldir / f"run_{today}.log", encoding="utf-8")
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    return logger

