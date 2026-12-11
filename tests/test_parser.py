import pytest
from src.ocr.engine import OCRItem
from src.ocr.parser import IDCardLayoutParser


def test_parser_standard_layout():
    # 模拟标准的身份证两行输出
    items = [
        OCRItem(
            box=[[100, 50], [250, 50], [250, 80], [100, 80]],
            text="姓名：张三",
            confidence=0.98,
            center_x=175.0,
            center_y=65.0,
            width=150.0,
            height=30.0,
        ),
        OCRItem(
            box=[[100, 200], [450, 200], [450, 230], [100, 230]],
            text="公民身份号码 11010119900307002X",
            confidence=0.95,
            center_x=275.0,
            center_y=215.0,
            width=350.0,
            height=30.0,
        ),
    ]

    result = IDCardLayoutParser.parse(items)
    assert result.name == "张三"
    assert result.id_number == "11010119900307002X"
    assert result.is_valid_id is True
    assert result.overall_confidence > 0.90


def test_parser_separated_labels_with_confusion():
    # 模拟姓名标签与文本分离，且身份证含形近字 0->O, X->K
    items = [
        OCRItem(
            box=[[50, 60], [100, 60], [100, 90], [50, 90]],
            text="姓名",
            confidence=0.95,
            center_x=75.0,
            center_y=75.0,
            width=50.0,
            height=30.0,
        ),
        OCRItem(
            box=[[120, 60], [180, 60], [180, 90], [120, 90]],
            text="李四",
            confidence=0.96,
            center_x=150.0,
            center_y=75.0,
            width=60.0,
            height=30.0,
        ),
        OCRItem(
            box=[[100, 200], [450, 200], [450, 230], [100, 230]],
            text="11O1O1199OO3O7OO2K",  # 0->O, X->K
            confidence=0.92,
            center_x=275.0,
            center_y=215.0,
            width=350.0,
            height=30.0,
        ),
    ]

    result = IDCardLayoutParser.parse(items)
    assert result.name == "李四"
    assert result.id_number == "11010119900307002X"
    assert result.is_valid_id is True

