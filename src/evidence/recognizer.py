"""
存证编号识别器
- 从带水印的存证照片中提取：存证编号(32位hex)、存证时间、学校/单位
- 从已重命名的输出文件名直接匹配名单人员
- SQLite断点缓存：已识别过的照片自动跳过
- 结果写入汇总Excel（每行一人：序号/姓名/身份证号/存证编号/存证时间/学校单位）
"""
from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Union

import cv2
import numpy as np
import openpyxl

from ..ocr.engine import OCREngine
from ..identity.excel_loader import ExcelRosterLoader, PersonRecord
from ..utils.hashing import FastFileHasher


@dataclass
class EvidenceRecognitionResult:
    """单张照片的存证识别结果"""
    filename: str
    file_hash: Optional[str] = None
    evidence_code: Optional[str] = None       # 存证编号（32位hex）
    evidence_time: Optional[str] = None         # 存证时间
    location: Optional[str] = None             # 学校/单位（如【已确认】示例学校/单位...）
    matched_name: Optional[str] = None         # 从文件名匹配到的姓名
    matched_index: Optional[str] = None       # 从文件名匹配到的序号
    matched_id: Optional[str] = None            # 匹配到的身份证号
    error: Optional[str] = None
    cached: bool = False                       # 是否来自缓存


class EvidenceRecognizer:
    """
    存证照片批量识别器（基于输出目录已重命名文件）
    """

    EVIDENCE_HEX_PATTERN = re.compile(r"[0-9a-fA-F]{32}")
    # 时间：兼容 "2026-10-12 09:47:37" 和 "2026-10-1209:47:37"（无空格）
    TIME_PATTERN = re.compile(r"(\d{4}-\d{2}-\d{2})\s*(\d{2}:\d{2}(?::\d{2})?)")
    # OCR形近字修正映射（hex中常见误识）
    HEX_CONFUSION = str.maketrans({
        "O": "0", "o": "0",
        "I": "1", "l": "1", "L": "1",
        "S": "5", "s": "5",
        "B": "8",
        "G": "6", "g": "6",
        "Z": "2", "z": "2",
    })

    def __init__(self, use_gpu: bool = True, cache_db_path: Optional[Union[str, Path]] = None):
        self.ocr = OCREngine.get_instance(use_gpu=use_gpu)
        self._roster_by_id: Dict[str, PersonRecord] = {}
        self._roster_by_name: Dict[str, PersonRecord] = {}
        self._cache_db: Optional[sqlite3.Connection] = None

        if cache_db_path:
            self._init_cache(Path(cache_db_path))

    def _init_cache(self, db_path: Path):
        """初始化SQLite缓存表"""
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self._cache_db = sqlite3.connect(str(db_path), timeout=30.0)
        self._cache_db.row_factory = sqlite3.Row
        self._cache_db.execute("""
            CREATE TABLE IF NOT EXISTS evidence_cache (
                file_hash TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                evidence_code TEXT,
                evidence_time TEXT,
                location TEXT,
                matched_name TEXT,
                matched_index TEXT,
                matched_id TEXT,
                recognized_at TEXT NOT NULL
            )
        """)
        self._cache_db.commit()

    def load_roster(self, excel_path: Union[str, Path]) -> List[PersonRecord]:
        """加载Excel名单用于姓名匹配"""
        loader = ExcelRosterLoader(excel_path)
        records = loader.load()
        self._roster_by_id = {}
        self._roster_by_name = {}
        for r in records:
            if r.id_number:
                self._roster_by_id[r.id_number.upper()] = r
            if r.name:
                # 同名只存第一个（输出目录已通过重命名消歧）
                if r.name.strip() not in self._roster_by_name:
                    self._roster_by_name[r.name.strip()] = r
        return records

    @staticmethod
    def _file_hash(path: Path) -> str:
        """快速文件指纹（复用 FastFileHasher）"""
        try:
            return FastFileHasher.compute_hash(path)
        except Exception:
            return hashlib.sha256(str(path).encode("utf-8")).hexdigest()

    def _get_cached(self, file_hash: str) -> Optional[EvidenceRecognitionResult]:
        """从缓存读取已识别结果"""
        if not self._cache_db:
            return None
        row = self._cache_db.execute(
            "SELECT * FROM evidence_cache WHERE file_hash = ?", (file_hash,)
        ).fetchone()
        if not row:
            return None
        return EvidenceRecognitionResult(
            filename=row["filename"],
            file_hash=row["file_hash"],
            evidence_code=row["evidence_code"],
            evidence_time=row["evidence_time"],
            location=row["location"],
            matched_name=row["matched_name"],
            matched_index=row["matched_index"],
            matched_id=row["matched_id"],
            cached=True,
        )

    def _save_cache(self, r: EvidenceRecognitionResult):
        """保存识别结果到缓存"""
        if not self._cache_db or not r.file_hash:
            return
        import datetime
        now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._cache_db.execute("""
            INSERT OR REPLACE INTO evidence_cache
                (file_hash, filename, evidence_code, evidence_time, location,
                 matched_name, matched_index, matched_id, recognized_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            r.file_hash, r.filename, r.evidence_code, r.evidence_time, r.location,
            r.matched_name, r.matched_index, r.matched_id, now
        ))
        self._cache_db.commit()

    def _extract_hex(self, all_text: str, items) -> Optional[str]:
        """
        多策略提取32位hex存证编号：
        1. 直接在全文中找连续32位hex
        2. 去除非hex字符后找32位子串（容错OCR插入空格/标点）
        3. 形近字修正后再匹配（O→0, I→1 等）
        4. 逐行处理（hex可能被OCR拆成两行）
        严格校验：真实MD5 hex必须包含足够的 a-f 字母，
        纯数字串（如身份证号拼接）一律丢弃。
        """
        def _valid(candidate: str) -> bool:
            c = candidate.lower()
            if len(c) != 32:
                return False
            # 必须全是0-9a-f
            if not re.fullmatch(r"[0-9a-f]{32}", c):
                return False
            # 至少包含3个 a-f 字母（真实MD5特征，纯数字串多为身份证号误命中）
            letter_cnt = sum(1 for ch in c if ch in "abcdef")
            return letter_cnt >= 3

        # 策略1：直接匹配
        m = self.EVIDENCE_HEX_PATTERN.search(all_text)
        if m:
            candidate = m.group(0).lower()
            if _valid(candidate):
                return candidate

        # 策略2：去除所有非hex字符后找32位连续串
        cleaned = re.sub(r"[^0-9a-fA-F]", "", all_text)
        m = re.search(r"[0-9a-fA-F]{32}", cleaned)
        if m and _valid(m.group(0)):
            return m.group(0).lower()

        # 策略3：形近字修正后再提取
        corrected = all_text.translate(self.HEX_CONFUSION)
        cleaned2 = re.sub(r"[^0-9a-fA-F]", "", corrected)
        m = re.search(r"[0-9a-fA-F]{32}", cleaned2)
        if m and _valid(m.group(0)):
            return m.group(0).lower()

        # 策略4：逐行处理（hex可能被OCR拆成两行）
        for it in items:
            t = it.text.translate(self.HEX_CONFUSION)
            c = re.sub(r"[^0-9a-fA-F]", "", t)
            if _valid(c):
                return c.lower()

        return None

    def _ocr_bottom_region(self, image: np.ndarray) -> list:
        """
        对底部水印区域裁剪、放大、增强对比度后再OCR。
        水印文字（存证编号/时间/位置）在原图中很小，整图OCR识别率低，
        单独裁剪底部约45%区域并放大2倍后识别率显著提升。
        """
        h, w = image.shape[:2]
        # 水印区域：从 52% 高度到底部
        y0 = int(h * 0.52)
        crop = image[y0:h, 0:w]
        # 放大2倍
        crop = cv2.resize(crop, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        # 轻度锐化增强边缘
        blur = cv2.GaussianBlur(crop, (0, 0), 1.5)
        crop = cv2.addWeighted(crop, 1.6, blur, -0.6, 0)
        return self.ocr.recognize(crop)

    def _extract_location(self, items) -> Optional[str]:
        """
        提取学校/单位位置文本：
        从包含【已确认】的行开始，到"视频仅保存"之前的所有连续行合并。
        按Y坐标（从上到下）排序，拼接完整位置信息。
        过滤噪声行（不含任何中文字符的行丢弃，防止环境英文字母混入）。
        """
        # 按垂直位置排序
        sorted_items = sorted(items, key=lambda it: it.center_y)

        def _has_chinese(s: str) -> bool:
            return bool(re.search(r"[\u4e00-\u9fff]", s))

        location_lines = []
        in_location = False
        for it in sorted_items:
            t = it.text.strip()
            if "【已确认】" in t:
                in_location = True
            if "视频仅保存" in t or "仅定位" in t:
                in_location = False
                continue
            if in_location:
                # 只保留含中文的行，过滤纯英文/数字噪声行
                if _has_chinese(t):
                    location_lines.append(t)

        if location_lines:
            joined = "".join(location_lines)
            # 清理尾部常见OCR噪声（孤立标点/字母）
            joined = re.sub(r"[A-Za-z\s]{2,}$", "", joined)
            # 从OCR破碎文本中提取：学校名 + 距离数字，重新拼成标准格式
            # 标准: 【已确认】XX学校（所选位置 距您约 NNN 米（1000 米内））
            body = joined.replace("【已确认】", "").replace("【已确认", "").strip()
            # 学校名：到第一个（/所选位置/距您约/数字+米 之前
            school = re.split(r"[（(]|所选位置|距您约|\d+\s*米", body, maxsplit=1)[0]
            school = re.sub(r"[）)\s]+$", "", school).strip()
            # 距离数字
            m_dist = re.search(r"距您约?\s*(\d+)\s*米", joined)
            dist = m_dist.group(1) if m_dist else None
            if school and dist:
                return f"【已确认】{school}（所选位置 距您约 {dist} 米（1000 米内））"
            if school:
                return f"【已确认】{school}"
            return joined
        return None

    def recognize_file(self, image_path: Union[str, Path]) -> EvidenceRecognitionResult:
        """识别单个文件（带缓存断点）"""
        p = Path(image_path)
        fhash = self._file_hash(p)

        # 断点续跑：先查缓存
        cached = self._get_cached(fhash)
        if cached and cached.evidence_code:
            return cached

        # 从文件名匹配人员（输出目录已重命名格式：序号+姓名+尾号）
        stem = p.stem
        matched_name = None
        matched_index = None
        matched_id = None
        for pname in sorted(self._roster_by_name.keys(), key=len, reverse=True):
            if pname in stem:
                person = self._roster_by_name[pname]
                matched_name = person.name
                matched_index = person.index
                matched_id = person.id_number
                break

        # OCR识别
        image = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            result = EvidenceRecognitionResult(
                filename=p.name, file_hash=fhash, matched_name=matched_name,
                matched_index=matched_index, matched_id=matched_id, error="无法解码图片"
            )
            return result

        items = self.ocr.recognize(image)
        # 额外对底部水印区域放大增强后OCR，提升小字识别率
        bottom_items = self._ocr_bottom_region(image)
        # 合并两路结果（底部区域优先，重复文本去重）
        seen = set()
        merged = []
        for it in bottom_items + items:
            key = it.text.strip()
            if key and key not in seen:
                seen.add(key)
                merged.append(it)
        # 用底部区域的items做位置/编号/时间提取更准
        ocr_items = bottom_items if bottom_items else items
        result = EvidenceRecognitionResult(
            filename=p.name, file_hash=fhash, matched_name=matched_name,
            matched_index=matched_index, matched_id=matched_id,
        )

        if not merged:
            result.error = "OCR未识别到文本"
            self._save_cache(result)
            return result

        all_text = " ".join(it.text for it in merged)

        # 1. 存证编号（32位hex）— 多策略容错提取，先查底部区域
        result.evidence_code = self._extract_hex(all_text, ocr_items)
        if not result.evidence_code:
            result.evidence_code = self._extract_hex(all_text, items)

        # 2. 存证时间 — 兼容日期时间之间无空格的情况，优先底部区域
        m = self.TIME_PATTERN.search(" ".join(it.text for it in ocr_items))
        if not m:
            m = self.TIME_PATTERN.search(all_text)
        if m:
            result.evidence_time = f"{m.group(1)} {m.group(2)}"

        # 3. 学校/单位 — 从【已确认】开始到"视频仅保存"之前的所有行
        result.location = self._extract_location(ocr_items)
        if not result.location:
            result.location = self._extract_location(items)

        if not result.evidence_code:
            result.error = "未识别到存证编号"

        self._save_cache(result)
        return result

    @staticmethod
    def write_results_to_excel(
        excel_path: Union[str, Path],
        results: List[EvidenceRecognitionResult],
    ) -> Dict:
        """
        将识别结果写入汇总Excel（每行一人）。
        目标列：序号、姓名、身份证号、存证编号、存证时间、学校/单位
        根据姓名/身份证号匹配已有行，更新存证编号/时间/单位列。
        """
        excel_path = Path(excel_path)
        if excel_path.suffix.lower() == ".xls":
            xlsx_path = excel_path.with_suffix(".xlsx")
            import pandas as pd
            df = pd.read_excel(excel_path, dtype=str)
            df.to_excel(xlsx_path, index=False)
            excel_path = xlsx_path

        wb = openpyxl.load_workbook(str(excel_path))
        ws = wb.active

        headers = {}
        for col_idx, cell in enumerate(ws[1], 1):
            headers[str(cell.value).strip() if cell.value else ""] = col_idx

        # 确保必要列存在
        needed = {
            "存证编号": None, "存证时间": None, "学校/单位": None,
            "姓名": None, "身份证号": None, "序号": None,
        }
        for h in needed:
            if h not in headers:
                new_col = ws.max_column + 1
                ws.cell(row=1, column=new_col, value=h)
                headers[h] = new_col

        name_col = headers["姓名"]
        id_col = headers["身份证号"]
        code_col = headers["存证编号"]
        time_col = headers["存证时间"]
        loc_col = headers["学校/单位"]

        # 构建行索引
        id_to_row = {}
        name_to_row = {}
        for row_idx in range(2, ws.max_row + 1):
            n = ws.cell(row=row_idx, column=name_col).value
            i = ws.cell(row=row_idx, column=id_col).value
            if i:
                id_to_row[str(i).strip().upper()] = row_idx
            if n:
                name_to_row[str(n).strip()] = row_idx

        written = 0
        skipped = 0
        details = []
        for r in results:
            if not r.evidence_code:
                skipped += 1
                continue

            target_row = None
            if r.matched_id:
                target_row = id_to_row.get(r.matched_id.upper())
            if not target_row and r.matched_name:
                target_row = name_to_row.get(r.matched_name.strip())

            if target_row:
                ws.cell(row=target_row, column=code_col, value=r.evidence_code)
                if r.evidence_time:
                    ws.cell(row=target_row, column=time_col, value=r.evidence_time)
                if r.location:
                    ws.cell(row=target_row, column=loc_col, value=r.location)
                written += 1
                details.append(f"✓ {r.matched_name or r.filename}: {r.evidence_code}")
            else:
                skipped += 1
                details.append(f"✗ {r.filename}: 未匹配到名单")

        wb.save(str(excel_path))
        return {
            "written": written,
            "skipped": skipped,
            "excel_path": str(excel_path),
            "details": details,
        }

    @staticmethod
    def load_reference_table(ref_xlsx_path: Union[str, Path]) -> Dict[str, dict]:
        """
        加载每日准确参考表（App导出的"当日水印信息*.xlsx"）。
        列：序号/存证编号/存证时间/学校/单位/.../缩略图（嵌入图片）。
        返回: { 存证编号(小写): {time, location, img_bytes, excel_row} }
        缩略图通过图片锚定行号关联到该行的存证编号。
        """
        wb = openpyxl.load_workbook(str(ref_xlsx_path))
        ws = wb.active

        headers = {}
        for c in ws[1]:
            if c.value:
                headers[str(c.value).strip()] = c.column

        code_col = headers.get("存证编号")
        time_col = headers.get("存证时间")
        loc_col = headers.get("学校/单位")

        code_map: Dict[str, dict] = {}
        if not code_col:
            wb.close()
            return code_map

        for row in range(2, ws.max_row + 1):
            code = ws.cell(row=row, column=code_col).value
            if not code:
                continue
            code = str(code).strip().lower()
            code_map[code] = {
                "time": ws.cell(row=row, column=time_col).value if time_col else None,
                "location": ws.cell(row=row, column=loc_col).value if loc_col else None,
                "excel_row": row,
                "img_bytes": None,
            }

        # 提取嵌入缩略图：anchor 0-based 行 -> 1-based Excel 行
        for im in getattr(ws, "_images", []):
            try:
                anchor_row_0 = im.anchor._from.row
                excel_row = anchor_row_0 + 1
                data = im._data()
                if isinstance(data, str):
                    with open(data, "rb") as fh:
                        data = fh.read()
                for info in code_map.values():
                    if info["excel_row"] == excel_row:
                        info["img_bytes"] = data
            except Exception:
                pass

        wb.close()
        return code_map

    @staticmethod
    def write_results_with_reference(
        summary_excel_path: Union[str, Path],
        results: List["EvidenceRecognitionResult"],
        ref_map: Optional[Dict[str, dict]] = None,
        thumb_col_name: str = "缩略图",
        thumb_px: tuple = (60, 80),
        thumb_source: str = "none",
        output_dir: Optional[Union[str, Path]] = None,
    ) -> Dict:
        """
        将识别结果写入汇总Excel。
        - ref_map 非空时，用准确表的时间/单位覆盖OCR结果；为空时用OCR结果
        - thumb_source:
            "none"   不嵌图
            "ref"    用准确表里的内嵌缩略图
            "output" 用 output_dir 里该人对应的原图（按结果filename找文件）
        按姓名/身份证号定位汇总表行。
        """
        import io
        from openpyxl.drawing.image import Image as XLImage

        summary_excel_path = Path(summary_excel_path)
        wb = openpyxl.load_workbook(str(summary_excel_path))
        ws = wb.active

        headers = {}
        for col_idx, cell in enumerate(ws[1], 1):
            headers[str(cell.value).strip() if cell.value else ""] = col_idx

        needed = {
            "存证编号": None, "存证时间": None, "学校/单位": None,
            "姓名": None, "身份证号": None, "序号": None, thumb_col_name: None,
        }
        for h in needed:
            if h not in headers:
                new_col = ws.max_column + 1
                ws.cell(row=1, column=new_col, value=h)
                headers[h] = new_col

        name_col = headers["姓名"]
        id_col = headers["身份证号"]
        code_col = headers["存证编号"]
        time_col = headers["存证时间"]
        loc_col = headers["学校/单位"]
        thumb_col = headers[thumb_col_name]
        thumb_letter = openpyxl.utils.get_column_letter(thumb_col)

        id_to_row: Dict[str, int] = {}
        name_to_row: Dict[str, int] = {}
        for row_idx in range(2, ws.max_row + 1):
            n = ws.cell(row=row_idx, column=name_col).value
            i = ws.cell(row=row_idx, column=id_col).value
            if i:
                id_to_row[str(i).strip().upper()] = row_idx
            if n:
                name_to_row[str(n).strip()] = row_idx

        out_dir = Path(output_dir) if output_dir else None

        def _add_image(target_row: int, img_bytes: bytes):
            try:
                xli = XLImage(io.BytesIO(img_bytes))
                xli.width = thumb_px[0]
                xli.height = thumb_px[1]
                xli.anchor = f"{thumb_letter}{target_row}"
                ws.add_image(xli)
                ws.row_dimensions[target_row].height = thumb_px[1] * 0.78
                return True
            except Exception:
                return False

        def _load_output_image(filename: str) -> Optional[bytes]:
            if not out_dir or not filename:
                return None
            p = out_dir / filename
            if not p.exists():
                # 尝试大小写/扩展名匹配
                for cand in out_dir.iterdir():
                    if cand.stem == Path(filename).stem:
                        p = cand
                        break
            if not p.exists():
                return None
            try:
                # 直接读原文件字节，不做任何压缩/缩放
                with open(p, "rb") as fh:
                    return fh.read()
            except Exception:
                return None

        written = 0
        thumb_count = 0
        skipped = 0
        resumed = 0
        details = []
        for r in results:
            if not r.evidence_code:
                skipped += 1
                continue

            target_row = None
            if r.matched_id:
                target_row = id_to_row.get(r.matched_id.upper())
            if not target_row and r.matched_name:
                target_row = name_to_row.get(r.matched_name.strip())
            if not target_row:
                skipped += 1
                details.append(f"✗ {r.filename}: 未匹配到名单")
                continue

            # 断点续跑：该行已写过存证编号则跳过，不覆盖
            existing = ws.cell(row=target_row, column=code_col).value
            if existing and str(existing).strip():
                resumed += 1
                details.append(f"⏭ {r.matched_name or r.filename}: 已填写(断点跳过)")
                continue

            ref = (ref_map or {}).get(str(r.evidence_code).lower()) or {}
            final_time = ref.get("time") or r.evidence_time
            final_loc = ref.get("location") or r.location

            ws.cell(row=target_row, column=code_col, value=r.evidence_code)
            if final_time:
                ws.cell(row=target_row, column=time_col, value=final_time)
            if final_loc:
                ws.cell(row=target_row, column=loc_col, value=final_loc)

            # 嵌入缩略图
            img_bytes = None
            if thumb_source == "ref":
                img_bytes = ref.get("img_bytes")
            elif thumb_source == "output":
                img_bytes = _load_output_image(r.filename)

            if img_bytes and _add_image(target_row, img_bytes):
                thumb_count += 1

            written += 1
            details.append(f"✓ {r.matched_name or r.filename}: {r.evidence_code}")

        wb.save(str(summary_excel_path))
        return {
            "written": written,
            "thumbnails": thumb_count,
            "skipped": skipped,
            "resumed": resumed,
            "excel_path": str(summary_excel_path),
            "details": details,
        }

