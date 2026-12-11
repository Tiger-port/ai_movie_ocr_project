from pathlib import Path
import openpyxl
import pytest
from src.identity.excel_loader import ExcelRosterLoader
from src.identity.validator import IDCardValidator


def test_excel_loader_string_index(tmp_path: Path):
    excel_file = tmp_path / "test_roster.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Sheet1"

    # 表头
    ws.append(["序号", "姓名", "身份证号"])

    # 数据行，专门设置带前导零的字符串序号与空格
    c = IDCardValidator.calculate_check_digit("11010119900307237")
    id1 = "11010119900307237" + c

    ws.append(["001", " 张三 ", f" {id1.lower()} "])
    ws.append(["002", "李四", "440308199901011234"])
    ws.append(["03", "王五", ""])

    wb.save(excel_file)

    loader = ExcelRosterLoader(excel_file)
    records = loader.load()

    assert len(records) == 3
    # 验证序号 001 没有被降解为 1
    assert records[0].index == "001"
    assert records[0].name == "张三"
    assert records[0].id_number == id1.upper()
    assert records[0].get_id_tail(4) == id1.upper()[-4:]

    # 验证索引检索
    found = loader.find_by_id(id1)
    assert found is not None
    assert found.name == "张三"

    by_name = loader.find_by_name("李四")
    assert len(by_name) == 1
    assert by_name[0].index == "002"

