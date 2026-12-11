from pathlib import Path
import pytest
from src.file_ops.renamer import VideoRenamer


def test_renamer_no_underscore_and_padding(tmp_path: Path):
    # 测试完全无下划线直接连缀
    renamer = VideoRenamer(
        template="{index}{name}{id_tail}",
        index_digits=3,
        id_tail_digits=4,
        conflict_suffix_format="({count})",
        copy_mode=True,
    )

    # 序号为 1，格式化为 3 位 001
    target_name = renamer.build_target_filename(
        index="1",
        name="张三",
        id_number="11010119900307002X",
        raw_filename="VID_20260916_0001.mp4",
        extension=".mp4",
    )
    # 应为 001张三002X.mp4 (完全无下划线)
    assert target_name == "001张三002X.mp4"


def test_renamer_custom_separator():
    # 测试连字符分隔
    renamer = VideoRenamer(
        template="{index}-{name}-{id_tail}",
        index_digits="original",
        id_tail_digits=6,
    )

    target_name = renamer.build_target_filename(
        index="05",
        name="李四",
        id_number="440308199901011234",
        raw_filename="VID_002.mp4",
        extension=".mp4",
    )
    assert target_name == "05-李四-011234.mp4"


def test_renamer_conflict_resolution(tmp_path: Path):
    output_dir = tmp_path / "output"
    output_dir.mkdir()

    # 创建一个模拟的源视频文件
    src_video = tmp_path / "test.mp4"
    src_video.write_text("dummy video content")

    renamer = VideoRenamer(
        template="{index}{name}{id_tail}",
        index_digits=3,
        id_tail_digits=4,
        conflict_suffix_format="({count})",
        copy_mode=True,
    )

    # 第一次处理
    res1 = renamer.process_file(
        src_path=src_video,
        target_dir=output_dir,
        index="1",
        name="张三",
        id_number="11010119900307002X",
    )
    assert res1.name == "001张三002X.mp4"
    assert res1.exists()

    # 第二次相同命名（模拟多视频同人），应自动变成自然括号递增消歧 (1)
    res2 = renamer.process_file(
        src_path=src_video,
        target_dir=output_dir,
        index="1",
        name="张三",
        id_number="11010119900307002X",
    )
    assert res2.name == "001张三002X(1).mp4"
    assert res2.exists()

    # 第三次应为 (2)
    res3 = renamer.process_file(
        src_path=src_video,
        target_dir=output_dir,
        index="1",
        name="张三",
        id_number="11010119900307002X",
    )
    assert res3.name == "001张三002X(2).mp4"
    assert res3.exists()
