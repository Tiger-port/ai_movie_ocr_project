import cv2
import numpy as np


class ImagePreprocessor:
    """
    针对身份证反光、低对比度、倾斜变形的专用图像增强器
    - LAB 空间 CLAHE 自适应直方图均衡化 (消除强光与局部反光阴影)
    - 保边滤波去除压缩噪点
    - 透视变换与仿射矫正 (Perspective Rectification)
    """

    @staticmethod
    def enhance_clahe(image: np.ndarray, clip_limit: float = 2.5, grid_size: int = 8) -> np.ndarray:
        """
        在 LAB 空间的亮度通道 (L) 上应用 CLAHE 增强对比度
        有效应对身份证覆膜反光、局部阴影与昏暗光线
        """
        if image is None or image.size == 0:
            return image

        if len(image.shape) == 2:
            clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=(grid_size, grid_size))
            return clahe.apply(image)

        lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
        l, a, b = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=(grid_size, grid_size))
        l_enhanced = clahe.apply(l)
        enhanced_lab = cv2.merge((l_enhanced, a, b))
        return cv2.cvtColor(enhanced_lab, cv2.COLOR_LAB2BGR)

    @staticmethod
    def denoise_bilateral(image: np.ndarray) -> np.ndarray:
        """双边滤波：在平滑高频压缩噪点的同时牢牢保持文字笔画边缘"""
        if image is None or image.size == 0:
            return image
        return cv2.bilateralFilter(image, d=5, sigmaColor=50, sigmaSpace=50)

    @staticmethod
    def perspective_transform_quad(image: np.ndarray, pts: np.ndarray) -> np.ndarray:
        """
        给定 4 个多边形角点，将其矫正为标准的矩形俯视视角
        pts 形状为 (4, 2)，顺时针或逆时针均可
        """
        rect = np.zeros((4, 2), dtype="float32")
        s = pts.sum(axis=1)
        rect[0] = pts[np.argmin(s)]  # 左上
        rect[2] = pts[np.argmax(s)]  # 右下

        diff = np.diff(pts, axis=1)
        rect[1] = pts[np.argmin(diff)]  # 右上
        rect[3] = pts[np.argmax(diff)]  # 左下

        (tl, tr, br, bl) = rect
        # 计算新图像的宽度
        width_a = np.sqrt(((br[0] - bl[0]) ** 2) + ((br[1] - bl[1]) ** 2))
        width_b = np.sqrt(((tr[0] - tl[0]) ** 2) + ((tr[1] - tl[1]) ** 2))
        max_width = max(int(width_a), int(width_b))

        # 计算新图像的高度
        height_a = np.sqrt(((tr[0] - br[0]) ** 2) + ((tr[1] - br[1]) ** 2))
        height_b = np.sqrt(((tl[0] - bl[0]) ** 2) + ((tl[1] - bl[1]) ** 2))
        max_height = max(int(height_a), int(height_b))

        if max_width <= 0 or max_height <= 0:
            return image

        dst = np.array([
            [0, 0],
            [max_width - 1, 0],
            [max_width - 1, max_height - 1],
            [0, max_height - 1]
        ], dtype="float32")

        m = cv2.getPerspectiveTransform(rect, dst)
        warped = cv2.warpPerspective(image, m, (max_width, max_height))
        return warped

