import os
import shutil
from pathlib import Path
from typing import Optional, Union


class VideoRenamer:
    """
    视频重命名与文件安全分流处理器
    - 支持自定义模板渲染（可完全无下划线，如 001张三1234.mp4）
    - 支持序号位数补零（如 3位补零 1 -> 001，亦可选择保持 Excel 原始格式）
    - 支持身份证后 N 位任意截取
    - 支持无下划线自然括号重名消歧 (1), (2)
    - 复制模式/移动模式安全切换
    """

    def __init__(
        self,
        template: str = "{index}{name}{id_tail}",
        index_digits: Union[int, str] = 3,
        id_tail_digits: int = 4,
        conflict_suffix_format: str = "({count})",
        copy_mode: bool = True,
    ):
        self.template = template
        self.index_digits = index_digits
        self.id_tail_digits = int(id_tail_digits)
        self.conflict_suffix_format = conflict_suffix_format
        self.copy_mode = copy_mode

    def format_index(self, raw_index: Union[str, int]) -> str:
        """
        根据配置格式化序号：
        - 若 index_digits 为 0 或 "original"，严格保留原始字符串
        - 若为数字 N (如 3)，不足 N 位自动在高位补 0 (如 1 -> "001")
        """
        idx_str = str(raw_index).strip()
        if not idx_str:
            return ""

        # 保持原样
        if str(self.index_digits).lower() in ["original", "0", "none", ""]:
            return idx_str

        # 尝试进行补零
        try:
            target_width = int(self.index_digits)
            if idx_str.isdigit():
                return idx_str.zfill(target_width)
            else:
                # 若包含非数字前缀/后缀（如 "A-1"），直接保留
                return idx_str
        except (ValueError, TypeError):
            return idx_str

    def format_id_tail(self, id_number: str) -> str:
        """截取身份证末尾指定位数字符"""
        if not id_number:
            return ""
        clean_id = id_number.strip().upper()
        if len(clean_id) <= self.id_tail_digits:
            return clean_id
        return clean_id[-self.id_tail_digits:]

    def build_target_filename(
        self,
        index: str,
        name: str,
        id_number: str,
        raw_filename: str,
        extension: str,
    ) -> str:
        """
        根据自定义模板构建最终文件名（不含重名消歧后缀）
        """
        fmt_index = self.format_index(index)
        fmt_id_tail = self.format_id_tail(id_number)
        raw_stem = Path(raw_filename).stem
        ext = extension if extension.startswith(".") else f".{extension}"

        # 替换模板中的占位符
        result = self.template.format(
            index=fmt_index,
            name=name,
            id_tail=fmt_id_tail,
            id=id_number,
            raw_name=raw_stem,
        )

        # 移除 Windows 文件名非法字符: < > : " / \ | ? *
        clean_result = "".join(c for c in result if c not in '<>:"/\\|?*')
        clean_result = clean_result.strip()

        return f"{clean_result}{ext}"

    def get_unique_target_path(self, target_dir: Path, base_filename: str) -> Path:
        """
        若目标文件已存在，使用自定义冲突后缀自动递增消歧，杜绝文件覆盖
        例如: 001张三1234.mp4 已存在 -> 001张三1234(1).mp4 -> 001张三1234(2).mp4
        """
        target_path = target_dir / base_filename
        if not target_path.exists():
            return target_path

        p = Path(base_filename)
        stem = p.stem
        ext = p.suffix

        count = 1
        while True:
            suffix = self.conflict_suffix_format.format(count=count)
            candidate_name = f"{stem}{suffix}{ext}"
            candidate_path = target_dir / candidate_name
            if not candidate_path.exists():
                return candidate_path
            count += 1

    def process_file(
        self,
        src_path: Union[str, Path],
        target_dir: Union[str, Path],
        index: str,
        name: str,
        id_number: str,
    ) -> Path:
        """
        执行文件复制或移动
        返回实际生成的最终文件路径
        """
        src = Path(src_path)
        tdir = Path(target_dir)
        tdir.mkdir(parents=True, exist_ok=True)

        if not src.exists():
            raise FileNotFoundError(f"源视频文件不存在: {src}")

        base_filename = self.build_target_filename(
            index=index,
            name=name,
            id_number=id_number,
            raw_filename=src.name,
            extension=src.suffix,
        )

        final_target = self.get_unique_target_path(tdir, base_filename)

        if self.copy_mode:
            # 复制并保留原始元数据与修改时间
            shutil.copy2(src, final_target)
        else:
            # 移动文件
            shutil.move(src, final_target)

        return final_target

    def dispatch_to_review(
        self,
        src_path: Union[str, Path],
        review_dir: Union[str, Path],
    ) -> Path:
        """
        将异常或低置信度视频安全分流到 review 目录中
        """
        src = Path(src_path)
        rdir = Path(review_dir)
        rdir.mkdir(parents=True, exist_ok=True)

        if not src.exists():
            raise FileNotFoundError(f"源视频文件不存在: {src}")

        target_path = self.get_unique_target_path(rdir, src.name)

        if self.copy_mode:
            shutil.copy2(src, target_path)
        else:
            shutil.move(src, target_path)

        return target_path

