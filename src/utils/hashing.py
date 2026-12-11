import hashlib
from pathlib import Path
from typing import Union


class FastFileHasher:
    """
    轻量快速视频指纹哈希器
    - 取文件头部 64KB + 尾部 64KB + 文件大小 + 修改时间 生成 SHA-256
    - 针对数 GB 级超大视频，哈希生成耗时 < 1ms，极速秒级判断断点续跑
    """

    CHUNK_SIZE = 64 * 1024  # 64 KB

    @classmethod
    def compute_hash(cls, file_path: Union[str, Path]) -> str:
        p = Path(file_path)
        if not p.exists():
            raise FileNotFoundError(f"文件不存在: {p}")

        stat = p.stat()
        file_size = stat.st_size
        mtime = stat.st_mtime

        hasher = hashlib.sha256()
        # 混入元数据
        hasher.update(f"{file_size}:{mtime}".encode("utf-8"))

        with open(p, "rb") as f:
            # 读取头部
            head_chunk = f.read(cls.CHUNK_SIZE)
            hasher.update(head_chunk)

            # 若文件大于 2 个 CHUNK_SIZE，读取尾部
            if file_size > cls.CHUNK_SIZE * 2:
                f.seek(-cls.CHUNK_SIZE, 2)
                tail_chunk = f.read(cls.CHUNK_SIZE)
                hasher.update(tail_chunk)

        return hasher.hexdigest()

