"""AI 会话日志：为论文中的“可复现实验”保留原始证据。

每次打开 AI 助手生成一个 JSONL 文件，记录：
- 模型/端点（不含 Key）
- 注入的实验快照
- 用户问题、模型回复、延迟
- AI 原始计划、校验后的计划、执行结果

默认写入 data/ai_sessions/，该目录已加入 .gitignore。
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIR = PROJECT_ROOT / "data" / "ai_sessions"


class AISessionLogger:
    def __init__(self, directory: Optional[Path] = None):
        self.directory = Path(directory) if directory is not None else DEFAULT_DIR
        self.directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.path = self.directory / f"session_{stamp}.jsonl"
        self._lock = threading.Lock()
        self._fh = self.path.open("a", encoding="utf-8")
        self.log("session_start")

    def log(self, event: str, **payload: Any) -> None:
        record: Dict[str, Any] = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "event": event,
        }
        record.update(payload)
        line = json.dumps(record, ensure_ascii=False, default=str)
        with self._lock:
            try:
                self._fh.write(line + "\n")
                self._fh.flush()
            except (OSError, ValueError):
                pass

    def close(self) -> None:
        with self._lock:
            try:
                self._fh.close()
            except Exception:
                pass

    def relative_path(self) -> str:
        try:
            return str(self.path.relative_to(PROJECT_ROOT))
        except ValueError:
            return str(self.path)
