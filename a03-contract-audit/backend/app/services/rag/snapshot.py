"""按知识库修订号复用的不可变检索快照。"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from threading import Lock
from typing import Callable, Hashable

import numpy as np


@dataclass(frozen=True)
class RetrievalSnapshot:
    revision: int
    docs: tuple[tuple, ...]
    bm25: object | None
    bm25_doc_ids: tuple[int, ...]
    vector_doc_ids: tuple[int, ...]
    vector_matrix: np.ndarray


@dataclass(frozen=True)
class RetrievalContext:
    """一次审查固定使用的知识快照与法规适用日期。"""

    snapshot: RetrievalSnapshot
    legal_as_of: date | None = None

    @property
    def revision(self) -> int:
        return self.snapshot.revision


class SnapshotStore:
    """保证同一快照身份只构建一次，完整构建后再替换当前值。"""

    def __init__(self) -> None:
        self._lock = Lock()
        self._identity: Hashable | None = None
        self._current: RetrievalSnapshot | None = None

    def get(
        self,
        identity: Hashable,
        builder: Callable[[], RetrievalSnapshot],
    ) -> RetrievalSnapshot:
        with self._lock:
            current = self._current
            if current is not None and self._identity == identity:
                return current
            built = builder()
            self._current = built
            self._identity = identity
            return built

    def get_if_present(self, identity: Hashable) -> RetrievalSnapshot | None:
        """仅查已完成快照，让调用方可在数据库事务外构建索引。"""
        with self._lock:
            if self._identity == identity:
                return self._current
            return None

    def clear(self) -> None:
        with self._lock:
            self._current = None
            self._identity = None
