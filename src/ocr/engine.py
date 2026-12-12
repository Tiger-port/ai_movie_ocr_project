import os
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional
import cv2
import numpy as np


def _setup_windows_cuda_env():
    """在 Windows 平台上自动补全 CUDA/cuDNN 动态库路径 (防止缺少 cudnn64_8.dll 或 cublas64_11.dll)"""
    if sys.platform != "win32":
        return

    candidate_dirs: List[str] = []

    # 1. 支持用户通过环境变量手动指定额外的 CUDA/cuDNN DLL 目录 (以分号分隔)
    extra_dirs = os.environ.get("CUDA_EXTRA_DLL_DIRS", "")
    if extra_dirs:
        candidate_dirs.extend([d.strip() for d in extra_dirs.split(os.pathsep) if d.strip()])

    # 2. 优先检测系统环境变量 CUDA_PATH
    cuda_path = os.environ.get("CUDA_PATH")
    if cuda_path:
        candidate_dirs.append(str(Path(cuda_path) / "bin"))

    # 3. 检测当前 Python 环境中 pip 安装的 nvidia-cudnn / nvidia-cublas / torch 动态库目录
    for sp in sys.path:
        if not sp:
            continue
        sp_path = Path(sp)
        for rel in (
            Path("nvidia") / "cudnn" / "bin",
            Path("nvidia") / "cublas" / "bin",
            Path("nvidia") / "cuda_runtime" / "bin",
            Path("torch") / "lib",
        ):
            dll_dir = sp_path / rel
            if dll_dir.exists() and dll_dir.is_dir():
                candidate_dirs.append(str(dll_dir))

    # 4. 通用 NVIDIA CUDA Toolkit 默认安装路径探测
    cuda_root = Path(r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA")
    if cuda_root.exists() and cuda_root.is_dir():
        for ver_dir in sorted(cuda_root.iterdir(), reverse=True):
            bin_dir = ver_dir / "bin"
            if bin_dir.exists() and bin_dir.is_dir():
                candidate_dirs.append(str(bin_dir))

    for c_dir in candidate_dirs:
        p = Path(c_dir)
        if p.exists() and p.is_dir():
            if str(p) not in os.environ.get("PATH", ""):
                os.environ["PATH"] = str(p) + os.pathsep + os.environ.get("PATH", "")
            try:
                os.add_dll_directory(str(p))
            except (AttributeError, OSError):
                pass


_setup_windows_cuda_env()
from paddleocr import PaddleOCR


@dataclass
class OCRItem:
    box: List[List[float]]
    text: str
    confidence: float
    center_x: float
    center_y: float
    width: float
    height: float


class OCREngine:
    """
    PaddleOCR GPU 引擎单例管理器
    - 支持限制初始显存分配 (gpu_mem)，避免占满显存
    - 强制开启文本方向旋转分类器 (use_angle_cls)
    - 自动结构化解析 OCR 返回的几何坐标与置信度
    """

    _instance: Optional["OCREngine"] = None
    _lock: threading.Lock = threading.Lock()

    def _is_v3(self) -> bool:
        try:
            import paddleocr as _pocr
            ver = str(getattr(_pocr, "__version__", "2.0"))
            return int(ver.split(".")[0]) >= 3
        except Exception:
            return False

    def _create_client(self, use_gpu: bool):
        """兼容 PaddleOCR 2.x 与 3.x 的客户端构建器"""
        if self._is_v3():
            self._v3_mode = True
            device = f"gpu:{self.gpu_id}" if use_gpu else "cpu"
            return PaddleOCR(
                lang="ch",
                device=device,
                use_doc_orientation_classify=False,
                use_doc_unwarping=False,
                use_textline_orientation=self.use_angle_cls,
                text_det_thresh=self.det_db_thresh,
                text_det_box_thresh=self.det_db_box_thresh,
            )

        self._v3_mode = False
        kwargs: dict = {
            "use_gpu": use_gpu,
            "use_angle_cls": self.use_angle_cls,
            "det_db_thresh": self.det_db_thresh,
            "det_db_box_thresh": self.det_db_box_thresh,
            "lang": "ch",
            "show_log": False,
        }
        if use_gpu:
            kwargs["gpu_id"] = self.gpu_id
            kwargs["gpu_mem"] = self.gpu_mem
        return PaddleOCR(**kwargs)

    def __init__(
        self,
        use_gpu: bool = True,
        gpu_id: int = 0,
        gpu_mem: int = 1500,
        use_angle_cls: bool = True,
        det_db_thresh: float = 0.3,
        det_db_box_thresh: float = 0.5,
    ):
        self.use_gpu = use_gpu
        self.gpu_id = gpu_id
        self.gpu_mem = gpu_mem
        self.use_angle_cls = use_angle_cls
        self.det_db_thresh = det_db_thresh
        self.det_db_box_thresh = det_db_box_thresh
        self._v3_mode = False

        try:
            self.ocr_client = self._create_client(use_gpu=self.use_gpu)
        except Exception:
            # 若 GPU 初始化异常，安全降级为 CPU 模式
            self.use_gpu = False
            self.ocr_client = self._create_client(use_gpu=False)

    @classmethod
    def get_instance(
        cls,
        use_gpu: bool = True,
        gpu_id: int = 0,
        gpu_mem: int = 1500,
        use_angle_cls: bool = True,
    ) -> "OCREngine":
        """获取或创建全局单例实例（线程安全）"""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls(
                        use_gpu=use_gpu,
                        gpu_id=gpu_id,
                        gpu_mem=gpu_mem,
                        use_angle_cls=use_angle_cls,
                    )
        return cls._instance

    def _fallback_to_cpu(self) -> None:
        """GPU 推理运行时缺少 CUDA/cuDNN 动态库时，安全降级至 CPU 模式"""
        with self._lock:
            if not self.use_gpu:
                return
            self.use_gpu = False
            self.ocr_client = self._create_client(use_gpu=False)

    def _run_raw_ocr(self, image: np.ndarray) -> Any:
        if self._v3_mode:
            if hasattr(self.ocr_client, "predict"):
                return self.ocr_client.predict(image)
            return self.ocr_client.ocr(image)
        return self.ocr_client.ocr(image, cls=self.use_angle_cls)

    def _parse_raw_results(self, raw_results: Any) -> List[OCRItem]:
        if not raw_results:
            return []

        items: List[OCRItem] = []

        # PaddleOCR 3.x 返回 Result 对象列表 (含 rec_texts / rec_scores / rec_polys 或 dt_polys)
        if self._v3_mode:
            for page in raw_results:
                if page is None:
                    continue
                res_dict = page.res if hasattr(page, "res") and isinstance(page.res, dict) else (
                    page if isinstance(page, dict) else {}
                )
                texts = res_dict.get("rec_texts") or []
                scores = res_dict.get("rec_scores") or []
                polys = res_dict.get("rec_polys") or res_dict.get("dt_polys") or []
                for idx, text in enumerate(texts):
                    text_clean = str(text).strip()
                    if not text_clean:
                        continue
                    conf = float(scores[idx]) if idx < len(scores) else 0.0
                    raw_poly = polys[idx] if idx < len(polys) else [[0, 0], [0, 0], [0, 0], [0, 0]]
                    pts = np.array(raw_poly, dtype=np.float32)
                    box = pts.tolist()
                    min_x, min_y = float(np.min(pts[:, 0])), float(np.min(pts[:, 1]))
                    max_x, max_y = float(np.max(pts[:, 0])), float(np.max(pts[:, 1]))
                    items.append(
                        OCRItem(
                            box=box,
                            text=text_clean,
                            confidence=conf,
                            center_x=(min_x + max_x) / 2.0,
                            center_y=(min_y + max_y) / 2.0,
                            width=max_x - min_x,
                            height=max_y - min_y,
                        )
                    )
            return items

        # PaddleOCR 2.x 返回 [[ [box, (text, conf)], ... ]]
        if raw_results[0] is None:
            return []

        for line in raw_results[0]:
            box, (text, conf) = line
            text_clean = str(text).strip()
            if not text_clean:
                continue

            pts = np.array(box, dtype=np.float32)
            min_x, min_y = float(np.min(pts[:, 0])), float(np.min(pts[:, 1]))
            max_x, max_y = float(np.max(pts[:, 0])), float(np.max(pts[:, 1]))
            items.append(
                OCRItem(
                    box=box,
                    text=text_clean,
                    confidence=float(conf),
                    center_x=(min_x + max_x) / 2.0,
                    center_y=(min_y + max_y) / 2.0,
                    width=max_x - min_x,
                    height=max_y - min_y,
                )
            )
        return items

    def recognize(self, image: np.ndarray) -> List[OCRItem]:
        """
        对图像执行 OCR 识别并返回结构化条目列表
        """
        if image is None or image.size == 0:
            return []

        try:
            raw_results = self._run_raw_ocr(image)
        except Exception as e:
            err_lower = str(e).lower()
            if self.use_gpu and any(
                k in err_lower for k in ("cudnn", "cuda", "cublas", "dynamic library", "gpu")
            ):
                self._fallback_to_cpu()
                try:
                    raw_results = self._run_raw_ocr(image)
                except Exception:
                    return []
            else:
                # 记录异常但避免主进程崩溃
                return []

        return self._parse_raw_results(raw_results)

    @staticmethod
    def _upscale_small(image: np.ndarray, min_width: int = 1280) -> np.ndarray:
        """小图放大：PaddleOCR 对宽边小于1280的图检测召回率明显下降"""
        h, w = image.shape[:2]
        if w >= min_width:
            return image
        scale = min_width / float(w)
        scale = min(scale, 3.0)
        return cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)

    def recognize_robust(self, image: np.ndarray, max_variants: int = 3) -> List[OCRItem]:
        """
        多版本融合 OCR（身份证识别增强）：
        - 对同一帧生成多种预处理版本（原图/CLAHE增强/去噪），分别 OCR
        - 小图自动放大
        - 合并所有版本的文本项（同文本去重，保留最高置信度）
        相比单版本 OCR，可显著提升反光、昏暗、覆膜身份证的号码/姓名召回率。
        """
        if image is None or image.size == 0:
            return []

        # 版本1：放大后的原图
        v1 = self._upscale_small(image)
        variants = [v1]

        # 版本1.5：激进放大（2.5x）——应对手持小卡/远距离拍摄，小文字检测召回
        try:
            h1, w1 = image.shape[:2]
            v_aggr = cv2.resize(image, (int(w1 * 2.5), int(h1 * 2.5)), interpolation=cv2.INTER_CUBIC)
            variants.append(v_aggr)
        except Exception:
            pass

        # 版本2：CLAHE 对比度增强（应对反光/阴影）
        try:
            lab = cv2.cvtColor(v1, cv2.COLOR_BGR2LAB)
            l, a, b = cv2.split(lab)
            clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
            l2 = clahe.apply(l)
            v2 = cv2.cvtColor(cv2.merge((l2, a, b)), cv2.COLOR_LAB2BGR)
            variants.append(v2)
        except Exception:
            pass

        # 版本3：双边滤波去噪（应对压缩噪点）
        try:
            v3 = cv2.bilateralFilter(v1, d=5, sigmaColor=50, sigmaSpace=50)
            variants.append(v3)
        except Exception:
            pass

        if max_variants == 1:
            variants = variants[:1]

        # 合并：按文本去重，保留最高置信度的项
        merged: dict = {}
        for v in variants:
            for it in self.recognize(v):
                key = it.text.replace(" ", "")
                if not key:
                    continue
                if key not in merged or it.confidence > merged[key].confidence:
                    merged[key] = it

        return list(merged.values())

