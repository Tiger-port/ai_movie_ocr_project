from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Union
import pandas as pd
from .validator import IDCardValidator


@dataclass
class PersonRecord:
    index: str          # 原始序号 (保留 001 前缀格式)
    name: str           # 姓名
    id_number: str      # 完整 18 位身份证号码 (清洗后)
    row_num: int        # 在 Excel 中的实际行号 (方便排查)

    def get_id_tail(self, digits: int = 4) -> str:
        """获取身份证末尾指定位数字符"""
        if not self.id_number or len(self.id_number) < digits:
            return self.id_number
        return self.id_number[-digits:]


class ExcelRosterLoader:
    """
    Excel 人员名单健壮读取器
    - 采用纯文本类型 (dtype=str) 读取，严防 001 被自动降解为 1
    - 自动清理首尾空格、制表符、回车
    - 自动清洗身份证号 (全角转半角、去空格、转大写 X)
    - 构建高效倒排索引 (按身份证、按姓名)
    """

    def __init__(
        self,
        excel_path: Union[str, Path],
        index_col: str = "序号",
        name_col: str = "姓名",
        id_col: str = "身份证号",
    ):
        self.excel_path = Path(excel_path)
        self.index_col = index_col
        self.name_col = name_col
        self.id_col = id_col

        self.records: List[PersonRecord] = []
        self.by_id: Dict[str, PersonRecord] = {}
        self.by_name: Dict[str, List[PersonRecord]] = {}
        self.invalid_records: List[Dict[str, str]] = []

    def load(self) -> List[PersonRecord]:
        """加载并解析 Excel 文件"""
        if not self.excel_path.exists():
            raise FileNotFoundError(f"Excel 列表文件不存在: {self.excel_path}")

        # 使用 dtype=str 确保所有字段均保留为字符串
        # 根据扩展名自动选择引擎：.xlsx -> openpyxl, .xls -> xlrd
        suffix = self.excel_path.suffix.lower()
        if suffix == ".xls":
            df = pd.read_excel(self.excel_path, dtype=str, engine="xlrd")
        else:
            df = pd.read_excel(self.excel_path, dtype=str, engine="openpyxl")
        df.columns = [str(c).strip() for c in df.columns]

        # 检查必需列是否存在
        missing_cols = []
        for col_name in [self.index_col, self.name_col, self.id_col]:
            if col_name not in df.columns:
                missing_cols.append(col_name)
        if missing_cols:
            raise ValueError(
                f"Excel 文件缺少必要列: {missing_cols}，当前表格表头为: {list(df.columns)}"
            )

        self.records.clear()
        self.by_id.clear()
        self.by_name.clear()
        self.invalid_records.clear()

        for idx, row in df.iterrows():
            row_idx = int(idx) + 2  # Excel 实际行号从第2行数据开始
            raw_index = "" if pd.isna(row[self.index_col]) else str(row[self.index_col]).strip()
            raw_name = "" if pd.isna(row[self.name_col]) else str(row[self.name_col]).strip()
            raw_id = "" if pd.isna(row[self.id_col]) else str(row[self.id_col]).strip()

            # 过滤全空行
            if not raw_index and not raw_name and not raw_id:
                continue

            # 身份证字符串规整
            cleaned_id = raw_id.replace(" ", "").replace("\t", "").replace("\r", "").replace("\n", "").upper()

            # 校验身份证有效性并记录
            is_valid, err_msg = IDCardValidator.validate(cleaned_id)
            if not is_valid:
                self.invalid_records.append({
                    "row": str(row_idx),
                    "index": raw_index,
                    "name": raw_name,
                    "raw_id": raw_id,
                    "reason": err_msg,
                })

            record = PersonRecord(
                index=raw_index,
                name=raw_name,
                id_number=cleaned_id,
                row_num=row_idx,
            )
            self.records.append(record)

            if cleaned_id:
                self.by_id[cleaned_id] = record

            if raw_name:
                if raw_name not in self.by_name:
                    self.by_name[raw_name] = []
                self.by_name[raw_name].append(record)

        return self.records

    def find_by_id(self, id_number: str) -> Optional[PersonRecord]:
        """根据身份证号精确查找"""
        if not id_number:
            return None
        return self.by_id.get(id_number.strip().upper())

    def find_by_name(self, name: str) -> List[PersonRecord]:
        """根据姓名查找记录 (返回匹配列表以防同名)"""
        if not name:
            return []
        return self.by_name.get(name.strip(), [])

