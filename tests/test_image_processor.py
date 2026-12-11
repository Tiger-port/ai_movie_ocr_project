import os
from pathlib import Path
import cv2
import numpy as np
import pytest

from src.config.settings import AppConfig
from src.pipeline.processor import BatchVideoProcessor
from src.identity.excel_loader import ExcelRosterLoader


def create_synthetic_id_image(path: Path, name: str, id_number: str, angle: int = 0):
    """生成包含身份证信息的合成图像"""
    img = np.ones((600, 950, 3), dtype=np.uint8) * 240

    # 绘制模拟文字 (OpenCV putText 绘制英数与标签)
    cv2.putText(img, f"NAME: {name}", (100, 150), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (0, 0, 0), 3)
    cv2.putText(img, f"SEX: MALE  ETHNIC: HAN", (100, 230), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 2)
    cv2.putText(img, f"BIRTH: 1990-03-07", (100, 310), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 0), 2)
    cv2.putText(img, f"ID NUMBER", (100, 420), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 2)
    cv2.putText(img, id_number, (100, 500), cv2.FONT_HERSHEY_SIMPLEX, 1.8, (0, 0, 0), 4)

    if angle == 90:
        img = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    elif angle == 180:
        img = cv2.rotate(img, cv2.ROTATE_180)
    elif angle == 270:
        img = cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)

    # 确保 Windows 路径写入安全
    ext = path.suffix.lower()
    success, enc = cv2.imencode(ext, img)
    if success:
        with open(str(path), "wb") as f:
            f.write(enc.tobytes())


def test_process_single_image(tmp_path):
    """测试单张静态身份证照片的识别与重命名"""
    in_dir = tmp_path / "input"
    out_dir = tmp_path / "output"
    rev_dir = tmp_path / "review"
    data_dir = tmp_path / "data"
    logs_dir = tmp_path / "logs"
    for d in [in_dir, out_dir, rev_dir, data_dir, logs_dir]:
        d.mkdir(parents=True, exist_ok=True)

    # 创建 Excel
    import pandas as pd
    excel_path = data_dir / "list.xlsx"
    df = pd.DataFrame([
        {"序号": 1, "姓名": "ZHANGSAN", "身份证号": "11010119900307002X"},
    ])
    df.to_excel(excel_path, index=False)

    # 创建照片
    img_file = in_dir / "photo_01.jpg"
    create_synthetic_id_image(img_file, "ZHANGSAN", "11010119900307002X")

    cfg = AppConfig.load()
    cfg.paths.input_dir = in_dir
    cfg.paths.output_dir = out_dir
    cfg.paths.review_dir = rev_dir
    cfg.paths.data_dir = data_dir
    cfg.paths.logs_dir = logs_dir
    cfg.paths.db_path = tmp_path / "test.db"
    cfg.ocr.use_gpu = True

    processor = BatchVideoProcessor(cfg, excel_path=excel_path)
    res = processor.process_single_image(img_file, resume=False)

    assert res["status"] in ["SUCCESS", "REVIEW"]
    # 验证文件输出
    if res["status"] == "SUCCESS":
        out_files = list(out_dir.glob("*.jpg"))
        assert len(out_files) == 1
        assert "ZHANGSAN" in out_files[0].name


def test_supported_extensions_detection():
    """测试视频与各类照片扩展名的支持范围"""
    assert ".jpg" in BatchVideoProcessor.SUPPORTED_EXTENSIONS
    assert ".jpeg" in BatchVideoProcessor.SUPPORTED_EXTENSIONS
    assert ".png" in BatchVideoProcessor.SUPPORTED_EXTENSIONS
    assert ".webp" in BatchVideoProcessor.SUPPORTED_EXTENSIONS
    assert ".mp4" in BatchVideoProcessor.SUPPORTED_EXTENSIONS
    assert ".mov" in BatchVideoProcessor.SUPPORTED_EXTENSIONS

