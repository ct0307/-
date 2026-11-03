"""显式、有限范围的向量回填；模型生成与知识写锁分离。"""
from __future__ import annotations

import hashlib
import json

from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.models import KnowledgeChunk
from app.services import audit_log
from app.services.rag import retriever
from app.services.rag.revision import (
    bump_knowledge_revision,
    current_knowledge_revision,
    lock_knowledge_revision,
)


_CAS_FIELDS = (
    "content", "retrieval_text", "chunk_schema_version", "content_hash",
    "embedding", "embedding_model", "embedding_dimension", "embedding_signature",
)
_EMBEDDING_FIELDS = (
    "embedding", "embedding_model", "embedding_dimension", "embedding_signature", "content_hash",
)


def embedding_state(chunk) -> str:
    """从现有字段派生向量状态，不把旧模型向量标为可用。"""
    if not chunk.embedding:
        return "missing"
    vector = retriever._parse_stored_vector(chunk.embedding)
    if vector is None:
        return "invalid"
    if (vector.size != settings.EMBED_DIM
            or chunk.embedding_dimension != settings.EMBED_DIM
            or chunk.embedding_model != retriever._configured_embedding_model()):
        return "incompatible"
    expected_hash = hashlib.sha256(
        (chunk.retrieval_text or chunk.content).encode("utf-8")
    ).hexdigest()
    if chunk.content_hash != expected_hash:
        return "incompatible"
    if chunk.chunk_schema_version:
        expected_signature = retriever.embedding_signature(
            backend=settings.EMBED_BACKEND.lower(),
            model=retriever._configured_embedding_model(),
            dimension=settings.EMBED_DIM,
            normalization=retriever._configured_normalization(),
            chunk_schema_version=chunk.chunk_schema_version,
        )
        if chunk.embedding_signature != expected_signature:
            return "incompatible"
    return "ready"


def repair_embeddings(
    db: Session, *, user_id: int, ids: list[int] | None = None,
    source: str | None = None, batch_size: int = 100, after_id: int = 0,
) -> dict:
    """仅修复给定批次，CAS 跳过模型调用期间已变化的行。"""
    if bool(ids) == bool(source) or not 1 <= batch_size <= 100:
        raise ValueError("必须指定且仅指定 ids 或 source，并限制 batch_size 为 1 至 100")
    query = db.query(KnowledgeChunk)
    if ids:
        if len(ids) > 100 or len(set(ids)) > batch_size:
            raise ValueError("单次最多指定 100 个知识 ID，batch_size 必须覆盖全部指定 ID")
        query = query.filter(KnowledgeChunk.id.in_(ids))
    else:
        query = query.filter(KnowledgeChunk.source == source, KnowledgeChunk.id > after_id)
    selected = query.order_by(KnowledgeChunk.id).limit(batch_size + 1).all()
    has_more = len(selected) > batch_size
    selected = selected[:batch_size]
    next_after_id = selected[-1].id if selected else after_id
    candidates = []
    for row in selected:
        if embedding_state(row) != "ready":
            candidates.append({column.name: getattr(row, column.name)
                               for column in KnowledgeChunk.__table__.columns})
    inspected = len(selected)
    skipped_valid = inspected - len(candidates)
    # 只读快照已复制为纯值，释放事务后才调用模型，避免长期占用知识锁。
    db.rollback()
    try:
        # 向量只取正文/检索文本；旧作用域即使损坏，也不应阻断纯向量修复。
        # 临时行使用合法作用域，提交时只复制 _EMBEDDING_FIELDS，不触碰真实作用域及审批。
        prepared = retriever.prepare_documents([
            {**candidate, "scope_mode": "global", "applicable_contract_types": [], "applicable_dimensions": []}
            for candidate in candidates
        ])
        lock_knowledge_revision(db, write=True)
        repaired = 0
        for old, replacement in zip(candidates, prepared):
            conditions = [KnowledgeChunk.id == old["id"]]
            conditions.extend(getattr(KnowledgeChunk, field) == old[field] for field in _CAS_FIELDS)
            repaired += db.query(KnowledgeChunk).filter(*conditions).update(
                {field: getattr(replacement, field) for field in _EMBEDDING_FIELDS},
                synchronize_session=False,
            )
        revision = bump_knowledge_revision(db) if repaired else current_knowledge_revision(db)
        result = {
            "inspected": inspected,
            "repaired": repaired,
            "skipped_valid": skipped_valid,
            "skipped_changed": len(candidates) - repaired,
            "next_after_id": next_after_id,
            "has_more": has_more,
            "revision": revision,
        }
        audit_log.record(db, user_id=user_id, action="repair_knowledge_embeddings",
                         target=source or "ids:" + ",".join(map(str, ids or [])),
                         detail=json.dumps(result, ensure_ascii=False, sort_keys=True))
        db.commit()
        return result
    except Exception:
        db.rollback()
        raise
