from __future__ import annotations
import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Dict, List, Optional, Tuple
from .validator import IDCardValidator

if TYPE_CHECKING:
    from ..ocr.parser import ParsedIDCardResult


@dataclass
class FusedFrameResult:
    consensus_id: Optional[str]
    consensus_name: Optional[str]
    overall_confidence: float
    has_multiple_ids: bool
    sampled_frame_count: int
    consistent_frame_count: int
    frame_details: List[dict] = field(default_factory=list)


class MultiFrameFusionEngine:
    """
    时域多帧加权融合引擎
    - 汇总单视频多个时间戳帧的识别结果
    - 基于画面清晰度、单字置信度与国标合法性进行多维加权投票
    - 自动拦截多身份证冲突场景 (如视频展示了两人以上的身份证)
    - 产出高可信的时域一致性评分
    """

    @classmethod
    def fuse(
        cls,
        frame_results: List[Tuple[float, ParsedIDCardResult, float]],
    ) -> FusedFrameResult:
        """
        frame_results: 列表项为 (timestamp, ParsedIDCardResult, sharpness_score)
        """
        if not frame_results:
            return FusedFrameResult(
                consensus_id=None,
                consensus_name=None,
                overall_confidence=0.0,
                has_multiple_ids=False,
                sampled_frame_count=0,
                consistent_frame_count=0,
            )

        # 统计有效候选
        id_weights: Dict[str, float] = defaultdict(float)
        id_counts: Dict[str, int] = defaultdict(int)
        name_weights: Dict[str, float] = defaultdict(float)
        valid_18_ids: set = set()
        details: List[dict] = []

        total_weight = 0.0

        for ts, res, sharpness in frame_results:
            # 单帧综合权重计算
            sharp_factor = 1.0 + math.log1p(max(0.0, sharpness) / 50.0)
            base_w = res.overall_confidence * sharp_factor

            # 若通过国标校验，赋予额外置信加权
            if res.is_valid_id and res.id_number:
                base_w *= 1.5
                valid_18_ids.add(res.id_number)

            total_weight += base_w

            if res.id_number:
                id_weights[res.id_number] += base_w
                id_counts[res.id_number] += 1

            if res.name:
                name_weights[res.name] += (res.name_confidence * sharp_factor)

            details.append({
                "timestamp": round(ts, 2),
                "id_number": res.id_number,
                "name": res.name,
                "is_valid": res.is_valid_id,
                "conf": round(res.overall_confidence, 3),
                "sharpness": round(sharpness, 1),
            })

        # 检查是否出现多张不同合法身份证
        if len(valid_18_ids) > 1:
            return FusedFrameResult(
                consensus_id=None,
                consensus_name=None,
                overall_confidence=0.0,
                has_multiple_ids=True,
                sampled_frame_count=len(frame_results),
                consistent_frame_count=0,
                frame_details=details,
            )

        # 选取票数与权重最高的身份证号
        best_id = None
        best_id_weight = 0.0
        if id_weights:
            best_id = max(id_weights.items(), key=lambda x: x[1])[0]
            best_id_weight = id_weights[best_id]

        # 选取权重最高的人名
        best_name = None
        if name_weights:
            best_name = max(name_weights.items(), key=lambda x: x[1])[0]

        # 计算时域一致性比率
        consistency_ratio = (best_id_weight / total_weight) if total_weight > 0 else 0.0
        consistent_count = id_counts.get(best_id, 0) if best_id else 0

        # 综合置信度融合
        if best_id:
            # 基础分为 0.7，加权时域一致性加成
            score = 0.6 * consistency_ratio + 0.4 * min(1.0, consistent_count / max(1, len(frame_results)))
            # 若满足国标合法性，保底上浮
            if best_id in valid_18_ids:
                score = max(0.85, score)
        else:
            score = 0.0

        return FusedFrameResult(
            consensus_id=best_id,
            consensus_name=best_name,
            overall_confidence=round(score, 3),
            has_multiple_ids=False,
            sampled_frame_count=len(frame_results),
            consistent_frame_count=consistent_count,
            frame_details=details,
        )

