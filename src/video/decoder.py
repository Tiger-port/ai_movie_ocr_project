from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from typing import Generator, List, Optional, Tuple, Union
import cv2
import numpy as np


@dataclass
class VideoMetadata:
    path: Path
    width: int
    height: int
    fps: float
    total_frames: int
    duration_sec: float
    is_vertical: bool

    @property
    def resolution_str(self) -> str:
        return f"{self.width}x{self.height}"


class VideoDecoder:
    """
    基于 OpenCV 的视频解码与精准帧提取器
    - 针对手机录制 HEVC / HDR10+ 视频进行帧序号寻址增强，杜绝 NAL unit 解码崩溃
    - 自动开启方向元数据自适应旋转 (CAP_PROP_ORIENTATION_AUTO)
    - 自动获取分辨率、帧率、时长等元数据
    - 健壮的异常视频拦截，防止进程因损坏或过短文件崩溃
    """

    def __init__(self, video_path: Union[str, Path]):
        self.video_path = Path(video_path)
        self.metadata = self._probe()

    def _open_capture(self) -> cv2.VideoCapture:
        """安全创建 VideoCapture 句柄并开启自动旋转"""
        cap = cv2.VideoCapture(str(self.video_path))
        if hasattr(cv2, "CAP_PROP_ORIENTATION_AUTO"):
            try:
                cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)
            except Exception:
                pass
        return cap

    def _probe(self) -> VideoMetadata:
        if not self.video_path.exists():
            raise FileNotFoundError(f"视频文件不存在: {self.video_path}")

        cap = self._open_capture()
        if not cap.isOpened():
            raise ValueError(f"无法打开视频或视频文件已损坏: {self.video_path}")

        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        fps = float(cap.get(cv2.CAP_PROP_FPS))
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))

        if fps <= 0 or total_frames <= 0:
            fps = 30.0 if fps <= 0 else fps
            duration_sec = total_frames / fps if total_frames > 0 else 0.0
        else:
            duration_sec = total_frames / fps

        cap.release()

        return VideoMetadata(
            path=self.video_path,
            width=width,
            height=height,
            fps=fps,
            total_frames=total_frames,
            duration_sec=duration_sec,
            is_vertical=(height > width),
        )

    def extract_frame_at_sec(self, timestamp_sec: float) -> Optional[np.ndarray]:
        """按指定秒数抽取一帧 (采用精准帧号定位，消除 HEVC 毫秒 Seek 乱序)"""
        if timestamp_sec < 0 or (self.metadata.duration_sec > 0 and timestamp_sec > self.metadata.duration_sec):
            return None

        cap = self._open_capture()
        if not cap.isOpened():
            return None

        target_frame = int(round(timestamp_sec * self.metadata.fps))
        if self.metadata.total_frames > 0:
            target_frame = min(target_frame, self.metadata.total_frames - 1)

        cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, target_frame))
        ret, frame = cap.read()
        cap.release()

        if ret and frame is not None and frame.size > 0:
            return frame
        return None

    def extract_frames_at_timestamps(
        self, timestamps: List[float]
    ) -> List[Tuple[float, np.ndarray]]:
        """
        批量在单次 cap 会话中按序抽取多个时间戳对应的帧
        - 使用 CAP_PROP_POS_FRAMES 稳定寻址，规避 HEVC 跨 NAL 错误
        返回: [(timestamp, frame), ...]
        """
        if not timestamps:
            return []

        sorted_ts = sorted(set(ts for ts in timestamps if ts >= 0))
        cap = self._open_capture()
        if not cap.isOpened():
            return []

        results: List[Tuple[float, np.ndarray]] = []
        fps = self.metadata.fps if self.metadata.fps > 0 else 30.0
        total_frames = self.metadata.total_frames

        try:
            for ts in sorted_ts:
                if self.metadata.duration_sec > 0 and ts > self.metadata.duration_sec:
                    continue

                target_frame = int(round(ts * fps))
                if total_frames > 0:
                    target_frame = min(target_frame, total_frames - 1)

                cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, target_frame))
                ret, frame = cap.read()
                if ret and frame is not None and frame.size > 0:
                    results.append((ts, frame))
        finally:
            cap.release()

        return results
