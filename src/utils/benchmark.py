import time
from typing import Optional
import paddle


class BenchmarkTracker:
    """
    系统处理吞吐与硬件性能基准追踪器
    - 测量单视频处理耗时与平均处理速度 (Videos/Min)
    - 记录 GPU 显存占用峰值
    - 统计成功率与人工复核率
    """

    def __init__(self):
        self.start_time: float = time.time()
        self.video_durations: list[float] = []
        self.ocr_durations: list[float] = []
        self.total_count: int = 0
        self.success_count: int = 0
        self.review_count: int = 0
        self.failed_count: int = 0

    def record_video(
        self,
        duration: float,
        ocr_duration: float,
        status: str,
    ) -> None:
        self.video_durations.append(duration)
        self.ocr_durations.append(ocr_duration)
        self.total_count += 1
        if status == "SUCCESS":
            self.success_count += 1
        elif status == "REVIEW":
            self.review_count += 1
        else:
            self.failed_count += 1

    def get_gpu_memory_info(self) -> str:
        """获取当前 Paddle GPU 显存分配情况"""
        try:
            if paddle.is_compiled_with_cuda() and paddle.device.cuda.device_count() > 0:
                alloc_bytes = paddle.device.cuda.memory_allocated(0)
                alloc_mb = alloc_bytes / (1024 * 1024)
                return f"GPU 显存占用: {alloc_mb:.1f} MB"
        except Exception:
            pass
        return "GPU 显存占用: N/A"

    def generate_report(self) -> str:
        total_time = max(0.001, time.time() - self.start_time)
        videos_per_minute = (self.total_count / total_time) * 60.0
        avg_video_time = (
            sum(self.video_durations) / len(self.video_durations)
            if self.video_durations
            else 0.0
        )
        avg_ocr_time = (
            sum(self.ocr_durations) / len(self.ocr_durations)
            if self.ocr_durations
            else 0.0
        )
        success_rate = (
            (self.success_count / self.total_count) * 100.0
            if self.total_count > 0
            else 0.0
        )
        review_rate = (
            (self.review_count / self.total_count) * 100.0
            if self.total_count > 0
            else 0.0
        )

        gpu_info = self.get_gpu_memory_info()

        report = f"""
========================================================
             基准测试与处理性能分析报告
========================================================
总耗时:            {total_time:.2f} 秒
总处理视频数:      {self.total_count} 个
处理吞吐量:        {videos_per_minute:.2f} 视频/分钟
单视频平均总耗时:  {avg_video_time:.2f} 秒
平均 OCR 计算耗时: {avg_ocr_time:.2f} 秒
{gpu_info}
--------------------------------------------------------
成功匹配 (SUCCESS): {self.success_count} ({success_rate:.1f}%)
需人工复核 (REVIEW):{self.review_count} ({review_rate:.1f}%)
处理失败 (FAILED):  {self.failed_count}
========================================================
"""
        return report.strip()

