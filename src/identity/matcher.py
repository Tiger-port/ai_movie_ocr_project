from dataclasses import dataclass
from enum import Enum
from typing import List, Optional, Tuple
from rapidfuzz.distance import Levenshtein
from .excel_loader import ExcelRosterLoader, PersonRecord
from .validator import IDCardValidator


class MatchStatus(str, Enum):
    SUCCESS = "SUCCESS"    # 匹配成功，可直接重命名
    REVIEW = "REVIEW"      # 需人工复核 (低置信度/未入库/姓名冲突)
    FAILED = "FAILED"      # 彻底失败 (完全未识别到有效信息)


@dataclass
class MatchResult:
    status: MatchStatus
    confidence_level: str          # "high", "medium", "low"
    confidence_score: float        # 0.0 ~ 1.0
    matched_record: Optional[PersonRecord]
    matched_index: Optional[str]
    matched_name: Optional[str]
    matched_id: Optional[str]
    reason: str


class ExcelClosedSetMatcher:
    """
    基于 Excel 人员名单的闭环先验匹配器
    - 第一优先级：身份证号 18 位精确匹配
    - 第二优先级：基于姓名的闭环候选校验与单字符容错校对
    - 第三优先级：全局最小编辑距离反查 (防止生僻字或严重噪点)
    - 严格遵循：绝对不单凭姓名确定身份，以身份证号为主，姓名为辅
    """

    VALID_SAFETY_LEVELS = ("strict", "balanced", "relaxed")

    def __init__(
        self,
        roster_loader: ExcelRosterLoader,
        high_threshold: float = 0.85,
        medium_threshold: float = 0.65,
        allow_medium_auto: bool = False,
        safety_level: str = "balanced",
    ):
        self.roster = roster_loader
        self.high_threshold = high_threshold
        self.medium_threshold = medium_threshold
        self.allow_medium_auto = allow_medium_auto
        self.safety_level = safety_level if safety_level in self.VALID_SAFETY_LEVELS else "balanced"

    def match(
        self,
        ocr_id: Optional[str],
        ocr_name: Optional[str],
        ocr_confidence: float = 1.0,
    ) -> MatchResult:
        """
        核心匹配策略
        """
        # 情况 1：未识别出任何身份证号码
        if not ocr_id:
            return MatchResult(
                status=MatchStatus.REVIEW,
                confidence_level="low",
                confidence_score=0.0,
                matched_record=None,
                matched_index=None,
                matched_name=ocr_name,
                matched_id=None,
                reason="未能从画面中提取到有效身份证号码",
            )

        clean_id = ocr_id.strip().upper()
        clean_name = ocr_name.strip() if ocr_name else ""

        # 策略 1：身份证号精确匹配
        exact_record = self.roster.find_by_id(clean_id)
        if exact_record:
            # 宽松模式（身份证直通）：只要 18 位身份证在名单中精确对上，直接通过，无需复核
            if self.safety_level == "relaxed":
                score = min(1.0, max(0.85, 0.90 * ocr_confidence + 0.10))
                if clean_name and exact_record.name == clean_name:
                    reason = "身份证号码与姓名双向精确匹配成功"
                elif clean_name and exact_record.name != clean_name:
                    reason = (
                        f"身份证号精确匹配直通[宽松模式]"
                        f"(识别姓名:'{clean_name}'，已采用名单姓名:'{exact_record.name}')"
                    )
                else:
                    reason = "身份证号精确匹配直通[宽松模式](采用名单姓名)"
                return MatchResult(
                    status=MatchStatus.SUCCESS,
                    confidence_level="high",
                    confidence_score=score,
                    matched_record=exact_record,
                    matched_index=exact_record.index,
                    matched_name=exact_record.name,
                    matched_id=exact_record.id_number,
                    reason=reason,
                )

            if clean_name and exact_record.name == clean_name:
                # 身份证与姓名完全双向吻合
                score = min(1.0, 0.95 * ocr_confidence + 0.05)
                if self.safety_level == "strict" and score < self.high_threshold:
                    return MatchResult(
                        status=MatchStatus.REVIEW,
                        confidence_level="medium",
                        confidence_score=score,
                        matched_record=exact_record,
                        matched_index=exact_record.index,
                        matched_name=exact_record.name,
                        matched_id=exact_record.id_number,
                        reason=f"严格模式下置信度({score:.2f})低于阈值({self.high_threshold:.2f})，转人工复核",
                    )
                return MatchResult(
                    status=MatchStatus.SUCCESS,
                    confidence_level="high",
                    confidence_score=score,
                    matched_record=exact_record,
                    matched_index=exact_record.index,
                    matched_name=exact_record.name,
                    matched_id=exact_record.id_number,
                    reason="身份证号码与姓名双向精确匹配成功",
                )
            elif clean_name and exact_record.name != clean_name:
                # 严格模式下，只要姓名不一致即送人工复核
                if self.safety_level == "strict":
                    return MatchResult(
                        status=MatchStatus.REVIEW,
                        confidence_level="medium",
                        confidence_score=0.60,
                        matched_record=exact_record,
                        matched_index=exact_record.index,
                        matched_name=exact_record.name,
                        matched_id=exact_record.id_number,
                        reason=f"严格模式拦截：身份证匹配但姓名不一致(识别:'{clean_name}', Excel:'{exact_record.name}')",
                    )
                # 身份证匹配，但识别出的姓名与 Excel 不一致（可能是同音错别字或生僻字，亦可能是假证）
                # 校验姓名相似度
                name_dist = Levenshtein.distance(clean_name, exact_record.name)
                if name_dist <= 1:
                    score = 0.88 * ocr_confidence
                    level = "high" if score >= self.high_threshold else "medium"
                    status = MatchStatus.SUCCESS if (level == "high" or self.allow_medium_auto) else MatchStatus.REVIEW
                    return MatchResult(
                        status=status,
                        confidence_level=level,
                        confidence_score=score,
                        matched_record=exact_record,
                        matched_index=exact_record.index,
                        matched_name=exact_record.name,
                        matched_id=exact_record.id_number,
                        reason=f"身份证精确匹配，姓名微小差异(识别:'{clean_name}', Excel:'{exact_record.name}')",
                    )
                else:
                    return MatchResult(
                        status=MatchStatus.REVIEW,
                        confidence_level="medium",
                        confidence_score=0.60,
                        matched_record=exact_record,
                        matched_index=exact_record.index,
                        matched_name=exact_record.name,
                        matched_id=exact_record.id_number,
                        reason=f"身份证精确匹配但姓名冲突(识别:'{clean_name}', Excel:'{exact_record.name}')",
                    )
            else:
                # 未识别出姓名，但身份证号精确入库且唯一
                score = 0.90 * ocr_confidence
                if self.safety_level == "strict":
                    return MatchResult(
                        status=MatchStatus.REVIEW,
                        confidence_level="medium",
                        confidence_score=score,
                        matched_record=exact_record,
                        matched_index=exact_record.index,
                        matched_name=exact_record.name,
                        matched_id=exact_record.id_number,
                        reason="严格模式拦截：未捕获到清晰姓名，需人工复核",
                    )
                level = "high" if score >= self.high_threshold else "medium"
                status = MatchStatus.SUCCESS if (level == "high" or self.allow_medium_auto) else MatchStatus.REVIEW
                return MatchResult(
                    status=status,
                    confidence_level=level,
                    confidence_score=score,
                    matched_record=exact_record,
                    matched_index=exact_record.index,
                    matched_name=exact_record.name,
                    matched_id=exact_record.id_number,
                    reason="身份证精确匹配成功(画面未捕获到清晰姓名，采用库中姓名)",
                )

        # 策略 2：身份证号码不在 Excel 中，但姓名在 Excel 中存在
        # 尝试通过闭环名单进行容错反查
        if clean_name:
            candidates = self.roster.find_by_name(clean_name)
            if len(candidates) == 1:
                candidate = candidates[0]
                dist = Levenshtein.distance(clean_id, candidate.id_number)
                # 若 18 位身份证中仅有 1 位出入 (比如因反光导致数字 8 变 0)
                if dist == 1:
                    score = 0.82 * ocr_confidence
                    level = "medium"
                    auto_pass = (
                        self.safety_level == "relaxed"
                        or (self.safety_level == "balanced" and self.allow_medium_auto)
                    )
                    status = MatchStatus.SUCCESS if auto_pass else MatchStatus.REVIEW
                    return MatchResult(
                        status=status,
                        confidence_level=level,
                        confidence_score=score,
                        matched_record=candidate,
                        matched_index=candidate.index,
                        matched_name=candidate.name,
                        matched_id=candidate.id_number,
                        reason=f"姓名吻合，身份证号1位微误(识别:'{clean_id}', Excel:'{candidate.id_number}')闭环校正",
                    )

        # 策略 3：未在 Excel 中找到匹配项
        return MatchResult(
            status=MatchStatus.REVIEW,
            confidence_level="low",
            confidence_score=0.30,
            matched_record=None,
            matched_index=None,
            matched_name=clean_name,
            matched_id=clean_id,
            reason=f"身份证号码({IDCardValidator.mask_id(clean_id)})未包含在 Excel 人员名单中",
        )

