from pathlib import Path
import cv2
import numpy as np
import openpyxl
from PIL import Image, ImageDraw, ImageFont
import pytest

from src.config.settings import AppConfig
from src.database.sqlite import TaskDatabase
from src.pipeline.processor import BatchVideoProcessor


def create_id_card_frame(width=1280, height=720, name="张三", id_num="11010119900307002X") -> np.ndarray:
    """使用 Windows 微软雅黑字体渲染逼真的身份证画面"""
    # 模拟真实室内环境背景
    img = np.ones((height, width, 3), dtype=np.uint8) * 180

    # 身份证矩形区域
    card_x1, card_y1 = 300, 150
    card_x2, card_y2 = 980, 570
    cv2.rectangle(img, (card_x1, card_y1), (card_x2, card_y2), (240, 245, 250), -1)
    cv2.rectangle(img, (card_x1, card_y1), (card_x2, card_y2), (100, 100, 100), 2)

    # 绘制文字 (PIL 绘制高质量中文)
    pil_img = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    draw = ImageDraw.Draw(pil_img)

    font_path = "C:/Windows/Fonts/msyh.ttc"
    font_large = ImageFont.truetype(font_path, 32)
    font_id = ImageFont.truetype(font_path, 36)

    # 绘制姓名与信息
    draw.text((card_x1 + 50, card_y1 + 50), f"姓名  {name}", fill=(0, 0, 0), font=font_large)
    draw.text((card_x1 + 50, card_y1 + 110), "性别  男    民族  汉", fill=(0, 0, 0), font=font_large)
    draw.text((card_x1 + 50, card_y1 + 170), "出生  1990 年 3 月 7 日", fill=(0, 0, 0), font=font_large)
    draw.text((card_x1 + 50, card_y1 + 230), "住址  北京市东城区景山前街4号", fill=(0, 0, 0), font=font_large)

    # 绘制公民身份号码
    draw.text((card_x1 + 50, card_y1 + 330), f"公民身份号码  {id_num}", fill=(0, 0, 0), font=font_id)

    res_bgr = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
    return res_bgr


def test_end_to_end_pipeline(tmp_path: Path):
    # 1. 准备目录
    input_dir = tmp_path / "input_videos"
    output_dir = tmp_path / "output_videos"
    review_dir = tmp_path / "review"
    data_dir = tmp_path / "data"
    logs_dir = tmp_path / "logs"
    cache_dir = tmp_path / "cache"

    for d in [input_dir, output_dir, review_dir, data_dir, logs_dir, cache_dir]:
        d.mkdir(parents=True, exist_ok=True)

    # 2. 准备 Excel 名单 (保持 001 文本前缀)
    excel_path = data_dir / "list.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["序号", "姓名", "身份证号"])
    ws.append(["001", "张三", "11010119900307002X"])
    ws.append(["002", "李四", "440308199901011234"])
    wb.save(excel_path)

    # 3. 生成测试视频 1：清晰张三身份证视频 (2 秒，30fps)
    vid1_path = input_dir / "VID_001.mp4"
    writer1 = cv2.VideoWriter(str(vid1_path), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (1280, 720))
    card_frame = create_id_card_frame(1280, 720, name="张三", id_num="11010119900307002X")
    for _ in range(60):
        writer1.write(card_frame)
    writer1.release()

    # 4. 生成测试视频 2：无身份证的模糊视频
    vid2_path = input_dir / "VID_002.mp4"
    writer2 = cv2.VideoWriter(str(vid2_path), cv2.VideoWriter_fourcc(*"mp4v"), 30.0, (640, 480))
    blur_img = np.ones((480, 640, 3), dtype=np.uint8) * 128
    blur_img = cv2.GaussianBlur(blur_img, (51, 51), 20)
    for _ in range(60):
        writer2.write(blur_img)
    writer2.release()

    # 5. 配置 AppConfig
    cfg = AppConfig()
    cfg.paths.input_dir = str(input_dir)
    cfg.paths.output_dir = str(output_dir)
    cfg.paths.review_dir = str(review_dir)
    cfg.paths.data_dir = str(data_dir)
    cfg.paths.logs_dir = str(logs_dir)
    cfg.paths.cache_dir = str(cache_dir)
    cfg.database.db_path = str(cache_dir / "tasks.db")

    # 无下划线模板: 序号(3位) + 姓名 + 身份证后4位 => 001张三002X.mp4
    cfg.output.filename_template = "{index}{name}{id_tail}"
    cfg.output.index_digits = 3
    cfg.output.id_tail_digits = 4
    cfg.video.scan_interval = 0.5
    cfg.video.blur_threshold = 10.0

    processor = BatchVideoProcessor(config=cfg, excel_path=excel_path)

    # 6. 执行第一轮批处理
    processor.process_all(input_dir=input_dir, resume=False)

    # 7. 验证输出结果
    # 视频 1 应成功重命名为 001张三002X.mp4 (完全无下划线)
    expected_output = output_dir / "001张三002X.mp4"
    assert expected_output.exists(), f"预期生成的文件不存在: {expected_output}"

    # 视频 2 应分流进入 review 目录
    expected_review = review_dir / "VID_002.mp4"
    assert expected_review.exists(), f"预期复核文件不存在: {expected_review}"

    # 8. 验证 SQLite 数据库状态
    db = TaskDatabase(cfg.database.db_path)
    summary = db.get_summary()
    assert summary["SUCCESS"] == 1
    assert summary["REVIEW"] == 1

    # 9. 验证断点续跑 (--resume)
    # 再次运行 process_all，耗时应极短且跳过视频 1
    processor.process_all(input_dir=input_dir, resume=True)
    # 结果依然保持
    assert expected_output.exists()

