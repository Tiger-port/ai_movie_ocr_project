from pathlib import Path
import openpyxl
import pytest
from src.identity.excel_loader import ExcelRosterLoader
from src.identity.matcher import ExcelClosedSetMatcher, MatchStatus
from src.identity.fusion import MultiFrameFusionEngine
from src.ocr.parser import ParsedIDCardResult


@pytest.fixture
def test_roster(tmp_path: Path) -> ExcelRosterLoader:
    excel_path = tmp_path / "roster.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["序号", "姓名", "身份证号"])
    ws.append(["001", "张三", "11010119900307002X"])
    ws.append(["002", "李四", "440308199901011234"])
    wb.save(excel_path)

    loader = ExcelRosterLoader(excel_path)
    loader.load()
    return loader


def test_matcher_exact_success(test_roster: ExcelRosterLoader):
    matcher = ExcelClosedSetMatcher(test_roster)
    res = matcher.match(
        ocr_id="11010119900307002X",
        ocr_name="张三",
        ocr_confidence=0.95,
    )
    assert res.status == MatchStatus.SUCCESS
    assert res.confidence_level == "high"
    assert res.matched_index == "001"
    assert res.matched_name == "张三"


def test_matcher_id_not_in_roster(test_roster: ExcelRosterLoader):
    matcher = ExcelClosedSetMatcher(test_roster)
    res = matcher.match(
        ocr_id="11010119900307010X",  # 这是一个合法的身份证，但未在 Excel 名单中
        ocr_name="赵六",
        ocr_confidence=0.95,
    )
    assert res.status == MatchStatus.REVIEW
    assert res.confidence_level == "low"
    assert res.matched_record is None


def test_matcher_safety_levels(test_roster: ExcelRosterLoader):
    # 1. 宽松模式（relaxed）：身份证号对上，即使姓名冲突或未识别姓名也直接通过
    relaxed = ExcelClosedSetMatcher(test_roster, safety_level="relaxed")
    res_conflict = relaxed.match(ocr_id="11010119900307002X", ocr_name="王五", ocr_confidence=0.70)
    assert res_conflict.status == MatchStatus.SUCCESS
    assert res_conflict.matched_name == "张三"

    res_no_name = relaxed.match(ocr_id="11010119900307002X", ocr_name=None, ocr_confidence=0.60)
    assert res_no_name.status == MatchStatus.SUCCESS
    assert res_no_name.matched_name == "张三"

    # 2. 严格模式（strict）：未识别姓名或姓名不一致均送复核
    strict = ExcelClosedSetMatcher(test_roster, safety_level="strict")
    res_strict_no_name = strict.match(ocr_id="11010119900307002X", ocr_name=None, ocr_confidence=0.98)
    assert res_strict_no_name.status == MatchStatus.REVIEW

    res_strict_diff = strict.match(ocr_id="11010119900307002X", ocr_name="张四", ocr_confidence=0.98)
    assert res_strict_diff.status == MatchStatus.REVIEW

    # 3. 标准模式（balanced）：姓名明显冲突仍送复核
    balanced = ExcelClosedSetMatcher(test_roster, safety_level="balanced")
    res_bal_conflict = balanced.match(ocr_id="11010119900307002X", ocr_name="王五", ocr_confidence=0.95)
    assert res_bal_conflict.status == MatchStatus.REVIEW


def test_multi_frame_fusion_voting():
    # 模拟 4 帧测试用例
    # 第 35.0 秒: 张三 11010119900307002X
    # 第 35.2 秒: 张三 11010119900307002X
    # 第 35.4 秒: 张三 11010119900307002B (偶发末位识别为 B)
    # 第 35.6 秒: 张三 11010119900307002X
    frame_results = [
        (35.0, ParsedIDCardResult("11010119900307002X", "张三", 0.95, 0.90, 0.93, True, ""), 85.0),
        (35.2, ParsedIDCardResult("11010119900307002X", "张三", 0.92, 0.90, 0.91, True, ""), 90.0),
        (35.4, ParsedIDCardResult("11010119900307002B", "张三", 0.70, 0.90, 0.76, False, ""), 60.0),
        (35.6, ParsedIDCardResult("11010119900307002X", "张三", 0.94, 0.90, 0.92, True, ""), 88.0),
    ]

    fused = MultiFrameFusionEngine.fuse(frame_results)
    assert fused.consensus_id == "11010119900307002X"
    assert fused.consensus_name == "张三"
    assert fused.has_multiple_ids is False
    assert fused.overall_confidence >= 0.85
    assert fused.consistent_frame_count == 3


def test_multi_frame_fusion_multiple_ids_conflict():
    # 模拟视频中先后晃过了两张不同人的有效身份证
    frame_results = [
        (10.0, ParsedIDCardResult("11010119900307002X", "张三", 0.95, 0.90, 0.93, True, ""), 85.0),
        (25.0, ParsedIDCardResult("11010119900307010X", "李四", 0.95, 0.90, 0.93, True, ""), 90.0),
    ]

    fused = MultiFrameFusionEngine.fuse(frame_results)
    assert fused.has_multiple_ids is True
    assert fused.consensus_id is None

