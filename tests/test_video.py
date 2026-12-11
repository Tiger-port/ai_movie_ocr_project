from pathlib import Path
import cv2
import numpy as np
import pytest
from src.video.decoder import VideoDecoder
from src.video.frame_filter import FrameFilter
from src.video.sampler import TwoStageVideoSampler
from src.ocr.preprocessor import ImagePreprocessor


@pytest.fixture
def sample_video(tmp_path: Path) -> Path:
    """生成一个包含清晰帧与模糊帧的合成测试视频 (3秒时长，30fps)"""
    video_file = tmp_path / "synthetic_test.mp4"
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    fps = 30.0
    width, height = 640, 480
    writer = cv2.VideoWriter(str(video_file), fourcc, fps, (width, height))

    for frame_idx in range(90):
        # 基础画面
        img = np.ones((height, width, 3), dtype=np.uint8) * 200

        if 30 <= frame_idx <= 60:
            # 在 1.0s ~ 2.0s 模拟清晰的身份证区域与文字
            cv2.rectangle(img, (100, 100), (540, 380), (255, 255, 255), -1)
            cv2.rectangle(img, (100, 100), (540, 380), (0, 0, 0), 2)
            cv2.putText(img, "NAME: ZHANG SAN", (120, 160), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 0), 2)
            cv2.putText(img, "ID: 11010119900307002X", (120, 320), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 0), 2)
        else:
            # 模糊帧 (高斯模糊)
            cv2.putText(img, "BLUR SCENE", (150, 200), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (50, 50, 50), 2)
            img = cv2.GaussianBlur(img, (31, 31), 15)

        writer.write(img)

    writer.release()
    return video_file


def test_video_decoder_metadata(sample_video: Path):
    decoder = VideoDecoder(sample_video)
    meta = decoder.metadata
    assert meta.width == 640
    assert meta.height == 480
    assert meta.total_frames == 90
    assert 2.9 <= meta.duration_sec <= 3.1
    assert not meta.is_vertical


def test_frame_filter_sharpness(sample_video: Path):
    decoder = VideoDecoder(sample_video)
    # 0.2 秒应该是模糊帧
    blur_frame = decoder.extract_frame_at_sec(0.2)
    assert blur_frame is not None
    blur_score = FrameFilter.calculate_sharpness(blur_frame)

    # 1.5 秒应该是清晰帧
    sharp_frame = decoder.extract_frame_at_sec(1.5)
    assert sharp_frame is not None
    sharp_score = FrameFilter.calculate_sharpness(sharp_frame)

    assert sharp_score > blur_score * 2.0


def test_sampler_coarse_and_fine(sample_video: Path):
    sampler = TwoStageVideoSampler(
        video_path=sample_video,
        scan_interval=1.0,
        fine_interval=0.2,
        fine_window=0.6,
        blur_threshold=10.0,
        max_candidate_frames=4,
    )

    # 模拟一个锚点检测器：当画面中出现特定亮度矩形时触发
    def checker(frame: np.ndarray) -> bool:
        return FrameFilter.calculate_sharpness(frame) > 50.0

    best_frames = sampler.sample_best_frames(candidate_checker=checker)
    assert len(best_frames) > 0
    # 返回的最优帧应该落在 1.0s ~ 2.0s 这一区间
    best_ts = best_frames[0].timestamp
    assert 0.8 <= best_ts <= 2.2


def test_image_preprocessor(sample_video: Path):
    decoder = VideoDecoder(sample_video)
    frame = decoder.extract_frame_at_sec(1.5)
    assert frame is not None

    enhanced = ImagePreprocessor.enhance_clahe(frame)
    assert enhanced.shape == frame.shape

    denoised = ImagePreprocessor.denoise_bilateral(enhanced)
    assert denoised.shape == frame.shape

