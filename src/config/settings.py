import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, Optional, Union
import yaml


@dataclass
class VideoSettings:
    scan_interval: float = 1.5
    fine_interval: float = 0.25
    fine_window: float = 1.5
    blur_threshold: float = 40.0
    max_candidate_frames: int = 6


@dataclass
class OCRSettings:
    use_gpu: bool = True
    gpu_id: int = 0
    gpu_mem: int = 1500
    use_angle_cls: bool = True
    det_db_thresh: float = 0.3
    det_db_box_thresh: float = 0.5
    rec_confidence_threshold: float = 0.60


@dataclass
class IdentitySettings:
    strict_mod11: bool = True
    verify_birth_date: bool = True
    auto_correct_confusable: bool = True
    min_name_length: int = 2
    max_name_length: int = 8


@dataclass
class MatchingSettings:
    safety_level: str = "balanced"  # "strict" | "balanced" | "relaxed" (身份证对上直过)
    high_threshold: float = 0.85
    medium_threshold: float = 0.65
    allow_medium_auto: bool = False
    excel_id_column: str = "身份证号"
    excel_name_column: str = "姓名"
    excel_index_column: str = "序号"


@dataclass
class OutputSettings:
    copy_mode: bool = True
    filename_template: str = "{index}{name}{id_tail}"
    index_digits: Union[int, str] = 3
    id_tail_digits: int = 4
    conflict_suffix_format: str = "({count})"


@dataclass
class PrivacySettings:
    mask_id_in_log: bool = True
    mask_id_in_csv: bool = True


@dataclass
class DatabaseSettings:
    db_path: str = "cache/task_cache.db"


@dataclass
class PathsSettings:
    input_dir: str = "input_videos"
    output_dir: str = "output_videos"
    review_dir: str = "review"
    data_dir: str = "data"
    logs_dir: str = "logs"
    cache_dir: str = "cache"


@dataclass
class AppConfig:
    video: VideoSettings = field(default_factory=VideoSettings)
    ocr: OCRSettings = field(default_factory=OCRSettings)
    identity: IdentitySettings = field(default_factory=IdentitySettings)
    matching: MatchingSettings = field(default_factory=MatchingSettings)
    output: OutputSettings = field(default_factory=OutputSettings)
    privacy: PrivacySettings = field(default_factory=PrivacySettings)
    database: DatabaseSettings = field(default_factory=DatabaseSettings)
    paths: PathsSettings = field(default_factory=PathsSettings)
    base_dir: Path = field(default_factory=lambda: Path("."))

    @classmethod
    def load(cls, config_path: Optional[Union[str, Path]] = None) -> "AppConfig":
        """加载配置文件，若未提供或不存在则使用安全默认值"""
        cfg = cls()
        if config_path is None:
            config_path = Path("config.yaml")
        else:
            config_path = Path(config_path)

        if config_path.exists():
            with open(config_path, "r", encoding="utf-8") as f:
                data: Dict[str, Any] = yaml.safe_load(f) or {}

            if "video" in data:
                cfg.video = VideoSettings(**data["video"])
            if "ocr" in data:
                cfg.ocr = OCRSettings(**data["ocr"])
            if "identity" in data:
                cfg.identity = IdentitySettings(**data["identity"])
            if "matching" in data:
                cfg.matching = MatchingSettings(**data["matching"])
            if "output" in data:
                cfg.output = OutputSettings(**data["output"])
            if "privacy" in data:
                cfg.privacy = PrivacySettings(**data["privacy"])
            if "database" in data:
                cfg.database = DatabaseSettings(**data["database"])
            if "paths" in data:
                cfg.paths = PathsSettings(**data["paths"])

        # 确保基础工作目录存在
        for path_attr in ["input_dir", "output_dir", "review_dir", "data_dir", "logs_dir", "cache_dir"]:
            target_p = Path(getattr(cfg.paths, path_attr))
            target_p.mkdir(parents=True, exist_ok=True)

        return cfg

    def to_dict(self) -> Dict[str, Any]:
        """导出可序列化为 config.yaml 的字典结构"""
        return {
            "video": asdict(self.video),
            "ocr": asdict(self.ocr),
            "identity": asdict(self.identity),
            "matching": asdict(self.matching),
            "output": asdict(self.output),
            "privacy": asdict(self.privacy),
            "database": asdict(self.database),
            "paths": {k: str(v) for k, v in asdict(self.paths).items()},
        }

