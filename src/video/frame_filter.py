import cv2
import numpy as np


class FrameFilter:
    """
    画面质量与清晰度分析器
    - 基于拉普拉斯算子 (Laplacian) 方差计算清晰度，自动剔除对焦模糊/运动残影帧
    - 亮度和反光区域评估
    - 横屏/竖屏自适应识别
    """

    @staticmethod
    def calculate_sharpness(frame: np.ndarray) -> float:
        """
        计算帧的清晰度得分 (Laplacian 方差)
        得分越高代表画面越清晰、边缘越锐利；严重模糊帧通常 < 30.0
        """
        if frame is None or frame.size == 0:
            return 0.0
        if len(frame.shape) == 3:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        else:
            gray = frame
        # 计算 64 位浮点拉普拉斯算子方差
        return float(cv2.Laplacian(gray, cv2.CV_64F).var())

    @staticmethod
    def is_blurry(frame: np.ndarray, threshold: float = 40.0) -> bool:
        """判断画面是否过糊"""
        return FrameFilter.calculate_sharpness(frame) < threshold

    @staticmethod
    def get_orientation_info(frame: np.ndarray) -> dict:
        """获取画面宽高比与方向信息"""
        h, w = frame.shape[:2]
        aspect_ratio = w / float(h)
        is_vertical = aspect_ratio < 1.0  # 竖屏视频 (如手机拍摄 9:16)
        return {
            "width": w,
            "height": h,
            "aspect_ratio": aspect_ratio,
            "is_vertical": is_vertical,
        }

    @staticmethod
    def evaluate_brightness(frame: np.ndarray) -> float:
        """
        计算画面平均灰度亮度 (0-255)
        过暗 (< 40) 或严重过曝反光 (> 220) 均不利于 OCR
        """
        if frame is None or frame.size == 0:
            return 0.0
        if len(frame.shape) == 3:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        else:
            gray = frame
        return float(np.mean(gray))

