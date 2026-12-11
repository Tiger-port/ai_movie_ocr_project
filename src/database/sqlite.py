import datetime
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional, Union


class TaskDatabase:
    """
    SQLite 任务缓存与断点续跑管理器
    - 记录视频指纹哈希、识别状态、匹配结果及输出路径
    - 程序二次启动或断点恢复时秒级跳过已完成项
    """

    def __init__(self, db_path: Union[str, Path]):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._get_connection() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS video_tasks (
                    file_hash TEXT PRIMARY KEY,
                    file_path TEXT NOT NULL,
                    file_size INTEGER NOT NULL,
                    mtime REAL NOT NULL,
                    status TEXT NOT NULL,
                    matched_index TEXT,
                    matched_name TEXT,
                    matched_id TEXT,
                    confidence_score REAL,
                    confidence_level TEXT,
                    final_filepath TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_file_path ON video_tasks(file_path)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_status ON video_tasks(status)")
            conn.commit()

    def get_task(self, file_hash: str) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            cursor = conn.execute("SELECT * FROM video_tasks WHERE file_hash = ?", (file_hash,))
            row = cursor.fetchone()
            if row:
                return dict(row)
            return None

    def save_task(
        self,
        file_hash: str,
        file_path: str,
        file_size: int,
        mtime: float,
        status: str,
        matched_index: Optional[str] = None,
        matched_name: Optional[str] = None,
        matched_id: Optional[str] = None,
        confidence_score: float = 0.0,
        confidence_level: str = "low",
        final_filepath: Optional[str] = None,
        error_message: Optional[str] = None,
    ) -> None:
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO video_tasks (
                    file_hash, file_path, file_size, mtime, status,
                    matched_index, matched_name, matched_id,
                    confidence_score, confidence_level, final_filepath,
                    error_message, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(file_hash) DO UPDATE SET
                    status = excluded.status,
                    matched_index = excluded.matched_index,
                    matched_name = excluded.matched_name,
                    matched_id = excluded.matched_id,
                    confidence_score = excluded.confidence_score,
                    confidence_level = excluded.confidence_level,
                    final_filepath = excluded.final_filepath,
                    error_message = excluded.error_message,
                    updated_at = excluded.updated_at
                """,
                (
                    file_hash, file_path, file_size, mtime, status,
                    matched_index, matched_name, matched_id,
                    confidence_score, confidence_level, final_filepath,
                    error_message, now_str, now_str
                ),
            )
            conn.commit()

    def get_summary(self) -> Dict[str, int]:
        """获取当前数据库统计概览"""
        with self._get_connection() as conn:
            cursor = conn.execute(
                "SELECT status, COUNT(*) as count FROM video_tasks GROUP BY status"
            )
            rows = cursor.fetchall()
            summary = {"SUCCESS": 0, "REVIEW": 0, "FAILED": 0, "TOTAL": 0}
            for r in rows:
                st = r["status"]
                cnt = r["count"]
                summary[st] = cnt
                summary["TOTAL"] += cnt
            return summary

    def get_review_tasks(self) -> List[Dict[str, Any]]:
        """获取所有待人工复核的任务列表"""
        with self._get_connection() as conn:
            cursor = conn.execute("SELECT * FROM video_tasks WHERE status = 'REVIEW' ORDER BY updated_at DESC")
            return [dict(r) for r in cursor.fetchall()]

    def get_all_tasks(self) -> List[Dict[str, Any]]:
        """获取所有任务记录列表"""
        with self._get_connection() as conn:
            cursor = conn.execute("SELECT * FROM video_tasks ORDER BY updated_at DESC")
            return [dict(r) for r in cursor.fetchall()]

    def get_tasks_by_status(self, status: str) -> List[Dict[str, Any]]:
        """按状态筛选任务列表"""
        with self._get_connection() as conn:
            cursor = conn.execute("SELECT * FROM video_tasks WHERE status = ? ORDER BY updated_at DESC", (status,))
            return [dict(r) for r in cursor.fetchall()]

