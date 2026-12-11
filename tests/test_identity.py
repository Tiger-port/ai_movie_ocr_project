import pytest
from src.identity.validator import IDCardValidator
from src.identity.corrector import IDCardCorrector


def test_validator_valid_ids():
    # 真实算法构造的标准测试用例 (生日、加权和校验码全合规)
    # 11010119900307002X
    valid_id_1 = "11010119900307002X"
    is_valid, msg = IDCardValidator.validate(valid_id_1)
    assert is_valid, msg

    # 440308199901011234 计算校验码
    c = IDCardValidator.calculate_check_digit("44030819990101123")
    valid_id_2 = "44030819990101123" + c
    is_valid, msg = IDCardValidator.validate(valid_id_2)
    assert is_valid, msg


def test_validator_invalid_cases():
    # 校验码不匹配 (末位应为 X，写成 0)
    assert not IDCardValidator.validate("110101199003070020")[0]
    # 出生日期非法 (不存在的2月30日)
    assert not IDCardValidator.validate("110101199002302371")[0]
    # 长度非法
    assert not IDCardValidator.validate("11010119900307002")[0]
    # 包含符号
    assert not IDCardValidator.validate("1101011990030700#X")[0]


def test_validator_mask():
    assert IDCardValidator.mask_id("11010119900307002X") == "1101**********002X"
    assert IDCardValidator.mask_id("123") == "***"


def test_corrector_shape_confusion():
    # 11010119900307002X，故意将 0 误写为 O，将 X 误写为 K
    garbled_id = "11O1O1199OO3O7OO2K"
    fixed_id, conf, desc = IDCardCorrector.correct(garbled_id)
    assert fixed_id == "11010119900307002X"
    assert conf >= 0.7

    # 17 位截断自动补全末位校验码
    c = IDCardValidator.calculate_check_digit("44030819990101123")
    fixed_id, conf, desc = IDCardCorrector.correct("44030819990101123")
    assert fixed_id == "44030819990101123" + c
