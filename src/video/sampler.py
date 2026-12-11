from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple, Union
import numpy as np
from .decoder import VideoDecoder, VideoMetadata
from .frame_filter import FrameFilter


@dataclass
class SampledFrame:
    timestamp: float
    frame: np.ndarray
    sharpness: float
    brightness: float
    feature_score: float = 0.0
    feature_desc: str = ""


class TwoStageVideoSampler:
    """
    基于现实二代身份证特征引导的双阶段自适应抽帧控制器
    
    针对真实手机录屏/翻拍习惯进行深度适配：
    1. 全时域低频扫描：规避开篇电脑屏幕时钟或片头干扰，绝不草率早停！
    2. 现实身份证特征评分引导：通过号码结构（省份/生日/校验码）与人像面标签定位证件展示区间
    3. 局部高频脉冲采样：对证件展示区间进行细筛，锁定最清晰、无反光、无运动拖影的黄金帧
    4. 综合排序输出：优先输出特征最完备、清晰度最高的 TOP-K 帧送入识别引擎
    """

    def __init__(
        self,
        video_path: Union[str, Path],
        scan_interval: float = 1.0,
        fine_interval: float = 0.25,
        fine_window: float = 1.0,
        blur_threshold: float = 40.0,
        max_candidate_frames: int = 6,
    ):
        self.decoder = VideoDecoder(video_path)
        self.scan_interval = max(0.5, float(scan_interval))
        self.fine_interval = max(0.1, float(fine_interval))
        self.fine_window = max(0.5, float(fine_window))
        self.blur_threshold = float(blur_threshold)
        self.max_candidate_frames = int(max_candidate_frames)

    @property
    def metadata(self) -> VideoMetadata:
        return self.decoder.metadata

    def generate_coarse_timestamps(self) -> List[float]:
        """生成全视频低频粗筛时间戳列表"""
        duration = self.metadata.duration_sec
        if duration <= 0:
            return [0.0]

        timestamps = []
        # 从 0.5 秒开始均匀扫描至视频末尾
        cur = 0.5
        while cur < duration:
            timestamps.append(round(cur, 2))
            cur += self.scan_interval

        if not timestamps:
            timestamps.append(round(duration / 2.0, 2))
        return timestamps

    def generate_fine_timestamps(self, center_timestamps: List[float]) -> List[float]:
        """围绕候选时间戳群生成高频细筛时间点"""
        all_fine_ts = set()
        for c_ts in center_timestamps:
            start = max(0.0, c_ts - self.fine_window)
            end = min(self.metadata.duration_sec, c_ts + self.fine_window)

            cur = start
            while cur <= end:
                all_fine_ts.add(round(cur, 2))
                cur += self.fine_interval

        return sorted(all_fine_ts)

    def sample_best_frames(
        self,
        candidate_evaluator: Optional[Callable[[np.ndarray], Any]] = None,
        candidate_checker: Optional[Callable[[np.ndarray], Any]] = None,
    ) -> List[SampledFrame]:
        """
        核心采样逻辑：
        1. 遍历视频低频粗扫帧，通过 candidate_evaluator 评估每帧的现实身份证特征得分与清晰度
        2. 全局统计所有含身份证特征的时间戳（绝不单次早停，杜绝前5秒电脑屏幕干扰）
        3. 对特征最显著的时间区间触发局部密集脉冲抽帧
        4. 按 (身份证特征得分 DESC, 清晰度 DESC) 双重排序，选取最优质帧
        """
        evaluator = candidate_evaluator or candidate_checker
        coarse_ts = self.generate_coarse_timestamps()
        coarse_frames = self.decoder.extract_frames_at_timestamps(coarse_ts)

        hit_frames: List[SampledFrame] = []
        sharp_fallback_frames: List[SampledFrame] = []

        for ts, frame in coarse_frames:
            sharpness = FrameFilter.calculate_sharpness(frame)
            if sharpness < self.blur_threshold:
                continue

            brightness = FrameFilter.evaluate_brightness(frame)

            feature_score = 0.0
            feature_desc = ""
            is_hit = False

            if evaluator:
                res = evaluator(frame)
                if isinstance(res, tuple):
                    is_hit = bool(res[0])
                    feature_score = float(res[1]) if len(res) > 1 else (1.0 if is_hit else 0.0)
                    feature_desc = str(res[2]) if len(res) > 2 else ""
                else:
                    is_hit = bool(res)
                    feature_score = 1.0 if is_hit else 0.0
                    feature_desc = "命中候选" if is_hit else ""

            sampled = SampledFrame(
                timestamp=ts,
                frame=frame,
                sharpness=sharpness,
                brightness=brightness,
                feature_score=feature_score,
                feature_desc=feature_desc,
            )

            if is_hit and feature_score > 0.3:
                hit_frames.append(sampled)
            else:
                sharp_fallback_frames.append(sampled)

        # 若粗筛中成功定位到了身份证特征时间点
        if hit_frames:
            # 选取特征得分最高的前 2 个时间中心点做局部细采样
            hit_frames.sort(key=lambda x: (x.feature_score, x.sharpness), reverse=True)
            center_ts_list = [f.timestamp for f in hit_frames[:2]]

            fine_ts = self.generate_fine_timestamps(center_ts_list)
            # 过滤掉粗筛已经抽过的相同时间戳
            existing_ts = set(f.timestamp for f in hit_frames)
            fine_ts = [t for t in fine_ts if t not in existing_ts]

            fine_raw_frames = self.decoder.extract_frames_at_timestamps(fine_ts)
            for ts, frame in fine_raw_frames:
                sharpness = FrameFilter.calculate_sharpness(frame)
                if sharpness < self.blur_threshold:
                    continue
                brightness = FrameFilter.evaluate_brightness(frame)

                f_score = 0.0
                f_desc = ""
                is_hit = True
                if candidate_evaluator:
                    is_hit, f_score, f_desc = candidate_evaluator(frame)

                # 细采中只保留确实含有身份证特征或高清晰度的帧
                if f_score > 0.2 or is_hit:
                    hit_frames.append(
                        SampledFrame(
                            timestamp=ts,
                            frame=frame,
                            sharpness=sharpness,
                            brightness=brightness,
                            feature_score=f_score,
                            feature_desc=f_desc,
                        )
                    )

            # 最终按：特征完备度优先，清晰度次之倒序排序
            hit_frames.sort(key=lambda x: (x.feature_score, x.sharpness), reverse=True)
            return hit_frames[: self.max_candidate_frames]

        # 若全片未检测到显著身份证特征，使用清晰度最高的粗筛帧作为保底
        sharp_fallback_frames.sort(key=lambda x: x.sharpness, reverse=True)
        return sharp_fallback_frames[: self.max_candidate_frames]
