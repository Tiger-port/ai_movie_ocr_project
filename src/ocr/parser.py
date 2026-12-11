from __future__ import annotations
import re
from dataclasses import dataclass, field
from typing import List, Optional, Tuple
from ..identity.corrector import IDCardCorrector
from ..identity.validator import IDCardValidator
from .engine import OCRItem


@dataclass
class ParsedIDCardResult:
    id_number: Optional[str]
    name: Optional[str]
    id_confidence: float
    name_confidence: float
    overall_confidence: float
    is_valid_id: bool
    gender: Optional[str] = None
    birth_date: Optional[str] = None
    province: Optional[str] = None
    semantic_evidences: List[str] = field(default_factory=list)
    description: str = ""


class IDCardLayoutParser:
    """
    基于现实二代居民身份证物理布局与法定语义规范的版面提取器
    
    现实物理结构与语义特征：
    1. 真实号码结构特征 (GB 11643-1999)：
       - 前2位合法省份代码 (11~65, 71, 81, 82)
       - 7~14位真实公历出生日期 (YYYYMMDD)
       - 17位性别码 (单数男，双数女)
       - 18位 ISO 7064:1983.MOD 11-2 校验码
    2. 人像面固定版式特征：
       - “公民身份号码”排在下方
       - “姓名”位于左上方
       - “性别”与“民族”在姓名下方
       - “出生”紧跟“YYYY年M月D日”
       - “住址”包含省、市、县、街道、门牌
    3. 语义多维交叉强校验：
       - 提取号码中的性别奇偶性与画面“男/女”一致
       - 提取号码中的出生年月日与画面“出生”字段一致
       - 提取号码中的地址码与画面住址省市一致
    """

    STOP_WORDS = {
        "姓名", "性别", "民族", "出生", "住址", "公民身份号码", "身份号码",
        "号码", "有效期限", "签发机关", "中华人民共和国", "居民身份证",
        "年", "月", "日", "男", "女", "汉", "省", "市", "区", "县", "路", "街", "号"
    }

    # 身份证号正则模式 (包含可能出现的形近字符 O, K 等)
    ID_PATTERN = re.compile(
        r"[1-9][0-9OIlZSB]{5}[1-2][0-9OIlZSB]{3}[0-1][0-9OIlZSB][0-3][0-9OIlZSB][0-9OIlZSB]{3}[0-9OIlZSBxXkK\*\+]"
    )

    # ------------------------------------------------------------------
    # 存证水印 / 覆盖层文本过滤器
    # 真实二代身份证面上绝不会出现的关键词与内容模式，
    # 用于在解析前剔除拍照 App 叠加在画面上的存证编号、坐标、时间戳等干扰文本。
    # ------------------------------------------------------------------
    WATERMARK_KEYWORDS = [
        "存证", "坐标", "经度", "纬度",
        "已确认", "照片仅作", "信息核验",
        "视频仅保存", "仅定位", "上云",
        "距您约", "所选位置",
        "水印", "拍摄时间", "拍摄地点", "时间戳",
    ]

    WATERMARK_PATTERNS = [
        # 长十六进制串 (MD5/SHA 哈希型存证编号，>=26 位连续 hex 字符)
        re.compile(r"[0-9a-fA-F]{26,}"),
        # 经纬度坐标对 (如 36.714389,116.856193)
        re.compile(r"\d{1,3}\.\d{2,},\s*\d{1,3}\.\d{2,}"),
        # ISO 格式日期时间戳 (如 2026-10-09 11:03:12)
        re.compile(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?"),
    ]

    # 存证编号精确模式 (32 位十六进制，MD5 哈希格式)
    EVIDENCE_PATTERN = re.compile(r"[0-9a-fA-F]{32}")

    @classmethod
    def is_watermark_text(cls, text: str) -> bool:
        """判断单条 OCR 文本是否属于存证水印/覆盖层文本"""
        t = text.replace(" ", "")
        for kw in cls.WATERMARK_KEYWORDS:
            if kw in t:
                return True
        for pat in cls.WATERMARK_PATTERNS:
            if pat.search(t):
                return True
        return False

    @classmethod
    def filter_watermark_items(cls, items: List[OCRItem]) -> List[OCRItem]:
        """从 OCR 结果列表中剔除存证水印/覆盖层文本，只保留身份证本体文字"""
        return [it for it in items if not cls.is_watermark_text(it.text)]

    @classmethod
    def evaluate_id_card_features(cls, items: List[OCRItem]) -> Tuple[bool, float, str]:
        """
        现实身份证特征鉴定器 (绝无草率的字符长度判定)：
        检查画面是否具备真实中国二代身份证的法定核心特征：
        1. 命中符合国标 GB 11643 的 18 位号码 (地址码合法 + 出生日期真实 + 校验码正确) -> 得分 1.0 (极高)
        2. 命中 18 位近似号码 (前2位省份代码匹配 + 出生日期公历合规) -> 得分 0.85
        3. 命中文本标签：“公民身份号码” 或 “居民身份证” -> 得分 +0.5
        4. 命中人像面固定标签组合（如“姓名”且“住址”，或“性别”且“民族”且“出生”） -> 得分 +0.4
        
        返回: (is_id_card: bool, feature_score: float, reason: str)
        """
        if not items:
            return False, 0.0, "画面无文本"

        # 剔除存证水印/覆盖层干扰文本
        items = cls.filter_watermark_items(items)
        if not items:
            return False, 0.0, "剔除水印层后无身份证本体文本"

        all_texts = [it.text.replace(" ", "") for it in items]
        full_text = "".join(all_texts)

        feature_score = 0.0
        reasons = []

        # 1. 检查是否存在符合现实身份证结构（省份+出生日期+校验码）的号码
        id_cand, id_conf, _ = cls.extract_id_candidate(items)
        if id_cand:
            is_valid, val_msg = IDCardValidator.validate(id_cand)
            if is_valid:
                feature_score += 0.9
                prov = IDCardValidator.get_province_name(id_cand)
                birth = IDCardValidator.get_birth_date_formatted(id_cand)
                gender = IDCardValidator.get_gender(id_cand)
                reasons.append(f"国标18位有效号码({id_cand[:6]}...{id_cand[-4:]}, {prov}, {birth}, {gender})")
            else:
                # 检查省份和出生日期是否至少现实合规
                if len(id_cand) >= 14 and IDCardValidator.verify_province(id_cand[:2]) and IDCardValidator.verify_birth_date(id_cand[6:14]):
                    feature_score += 0.7
                    reasons.append(f"现实结构疑似号码({id_cand[:6]}...{id_cand[-4:]})")

        # 2. 检查法定版面核心关键词
        statutory_labels = ["公民身份号码", "居民身份证", "身份号码"]
        if any(lbl in full_text for lbl in statutory_labels):
            feature_score += 0.4
            reasons.append("法定标签(公民身份号码/居民身份证)")

        # 3. 检查人像面固定字段组合
        fixed_fields = [k for k in ["姓名", "性别", "民族", "出生", "住址"] if k in full_text]
        if len(fixed_fields) >= 3:
            feature_score += 0.4
            reasons.append(f"人像面标签组合({'+'.join(fixed_fields)})")
        elif len(fixed_fields) >= 2:
            feature_score += 0.25
            reasons.append(f"基础标签组合({'+'.join(fixed_fields)})")

        is_id_card = feature_score >= 0.5
        reason_str = " | ".join(reasons) if reasons else "未检测到现实身份证特征"

        return is_id_card, min(1.0, feature_score), reason_str

    @classmethod
    def extract_id_candidate(cls, items: List[OCRItem]) -> Tuple[Optional[str], float, Optional[OCRItem]]:
        """
        从 OCR 结果中提取身份证号码
        返回: (修正后的身份证号, 置信度, 对应的OCRItem)
        """
        best_id: Optional[str] = None
        best_conf: float = 0.0
        best_item: Optional[OCRItem] = None

        # 策略 1：检查单条文本中是否直接包含或部分包含身份证号
        for item in items:
            raw_t = item.text.replace(" ", "").upper()

            # 去除前缀（如“公民身份号码”、“号码”等）
            for prefix in ["公民身份号码", "身份号码", "号码", "NO", "ID", ":", "："]:
                if raw_t.startswith(prefix):
                    raw_t = raw_t[len(prefix):]

            # 匹配 17 或 18 位连续候选串
            match = cls.ID_PATTERN.search(raw_t)
            candidate_str = match.group(0) if match else raw_t

            if 17 <= len(candidate_str) <= 19:
                fixed_id, corr_conf, _ = IDCardCorrector.correct(candidate_str)
                if fixed_id:
                    total_conf = item.confidence * corr_conf
                    if total_conf > best_conf:
                        best_id = fixed_id
                        best_conf = total_conf
                        best_item = item

        # 策略 2：若单行未找到，尝试在“公民身份号码”标签右方或下方寻找拼接数字
        if not best_id:
            label_item = None
            for item in items:
                if "身份号码" in item.text or "公民身份" in item.text:
                    label_item = item
                    break

            if label_item:
                candidate_items = []
                for item in items:
                    if item == label_item:
                        continue
                    # 水平邻域: y 轴差值小，x 在右方
                    y_diff = abs(item.center_y - label_item.center_y)
                    if y_diff < label_item.height * 1.5 and item.center_x > label_item.center_x:
                        candidate_items.append(item)
                    # 下方紧邻: y 在下方，x 接近
                    elif (
                        0 < (item.center_y - label_item.center_y) < label_item.height * 3.0
                        and abs(item.center_x - label_item.center_x) < label_item.width
                    ):
                        candidate_items.append(item)

                for item in candidate_items:
                    raw_t = item.text.replace(" ", "").upper()
                    fixed_id, corr_conf, _ = IDCardCorrector.correct(raw_t)
                    if fixed_id:
                        total_conf = item.confidence * corr_conf
                        if total_conf > best_conf:
                            best_id = fixed_id
                            best_conf = total_conf
                            best_item = item

        return best_id, best_conf, best_item

    @classmethod
    def extract_name_candidate(
        cls,
        items: List[OCRItem],
        id_item: Optional[OCRItem] = None,
    ) -> Tuple[Optional[str], float]:
        """
        从 OCR 结果中提取人员姓名
        返回: (姓名, 置信度)
        """
        # 策略 1：检查是否直接包含“姓名”前缀（如“姓名：张三”或“姓名张三”）
        for item in items:
            t = item.text.replace(" ", "")
            if t.startswith("姓名") or t.startswith("姓:"):
                # 去除前缀
                name_part = re.sub(r"^[姓名\:\：\s]+", "", t)
                # 提取汉字 (2~6个中文字符)
                name_match = re.findall(r"[\u4e00-\u9fa5]{2,6}", name_part)
                if name_match:
                    name = name_match[0]
                    if name not in cls.STOP_WORDS:
                        return name, item.confidence

        # 策略 2：寻找独立的“姓名”标签，在其几何右侧寻找候选文本
        name_label_item = None
        for item in items:
            t = item.text.replace(" ", "")
            if t in ["姓名", "姓", "名"]:
                name_label_item = item
                break

        if name_label_item:
            best_name = None
            best_conf = 0.0
            min_dist = float("inf")

            for item in items:
                if item == name_label_item:
                    continue
                # 水平对齐：y 坐标接近，x 坐标在右方
                y_diff = abs(item.center_y - name_label_item.center_y)
                x_diff = item.center_x - name_label_item.center_x
                if y_diff < name_label_item.height * 1.2 and 0 < x_diff < name_label_item.width * 5.0:
                    t = item.text.replace(" ", "")
                    # 校验是否为合规中文名字 (2-6个纯中文字符，不含停用词)
                    if re.fullmatch(r"[\u4e00-\u9fa5]{2,6}", t) and t not in cls.STOP_WORDS:
                        dist = (x_diff ** 2 + y_diff ** 2) ** 0.5
                        if dist < min_dist:
                            min_dist = dist
                            best_name = t
                            best_conf = item.confidence

            if best_name:
                return best_name, best_conf

        # 策略 3：若无标签，根据身份证相对几何布局（身份证号在底部，姓名通常在左上方）启发式推测
        if id_item:
            candidates: List[Tuple[str, float, float]] = []
            for item in items:
                # 必须在身份证号上方较远处
                if item.center_y < (id_item.center_y - id_item.height * 2.0):
                    t = item.text.replace(" ", "")
                    if re.fullmatch(r"[\u4e00-\u9fa5]{2,4}", t) and t not in cls.STOP_WORDS:
                        candidates.append((t, item.confidence, item.center_y))

            if candidates:
                candidates.sort(key=lambda c: c[2])
                return candidates[0][0], candidates[0][1]

        return None, 0.0

    @classmethod
    def parse(cls, items: List[OCRItem]) -> ParsedIDCardResult:
        """
        全面解析当前帧中的身份证信息，并执行跨字段现实语义交叉强校验
        """
        # 剔除存证水印/覆盖层干扰文本，只保留身份证本体文字
        items = cls.filter_watermark_items(items)

        id_number, id_conf, id_item = cls.extract_id_candidate(items)
        name, name_conf = cls.extract_name_candidate(items, id_item)

        is_valid = False
        gender = None
        birth_date = None
        province = None
        semantic_evidences = []
        cross_score = 0.0

        all_detected_texts = [it.text for it in items]

        if id_number:
            is_valid, _ = IDCardValidator.validate(id_number)
            gender = IDCardValidator.get_gender(id_number)
            birth_date = IDCardValidator.get_birth_date_formatted(id_number)
            province = IDCardValidator.get_province_name(id_number)

            # 跨字段现实语义交叉校验 (性别、生日、发证省份与住址)
            cross_score, semantic_evidences = IDCardValidator.cross_validate_semantics(
                id_number=id_number,
                detected_texts=all_detected_texts,
            )

        # 计算综合置信度:
        # 号码占 60%，姓名占 25%，跨字段语义一致性占 15%
        if id_number and name:
            base_conf = (id_conf * 0.6) + (name_conf * 0.25) + (cross_score * 0.15)
            # 若国标校验通过且有语义交叉佐证，直接加权置信度
            if is_valid and cross_score > 0:
                overall_conf = min(1.0, base_conf + 0.1)
            else:
                overall_conf = base_conf
        elif id_number:
            overall_conf = (id_conf * 0.7) + (cross_score * 0.15)
        else:
            overall_conf = 0.0

        ev_text = f" [证据: {'; '.join(semantic_evidences)}]" if semantic_evidences else ""
        desc = (
            f"ID: {id_number or '未检测到'} (置信度:{id_conf:.2f}, 省份:{province or '未知'}, 生日:{birth_date or '未知'}, 性别:{gender or '未知'}), "
            f"姓名: {name or '未检测到'} (置信度:{name_conf:.2f}){ev_text}"
        )

        return ParsedIDCardResult(
            id_number=id_number,
            name=name,
            id_confidence=id_conf,
            name_confidence=name_conf,
            overall_confidence=overall_conf,
            is_valid_id=is_valid,
            gender=gender,
            birth_date=birth_date,
            province=province,
            semantic_evidences=semantic_evidences,
            description=desc,
        )
