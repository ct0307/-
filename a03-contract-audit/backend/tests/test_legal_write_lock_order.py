"""使用三条合成法条验证权威写入口先锁修订、后改知识。"""
import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from app.db.session import Base
from app.llm.base import LLMError
from app.models.models import KnowledgeChunk
from app.services.rag import known_corrections, legal_import, legal_sync, retriever
from app.services.rag.legal_sources import load_manifest
from app.services.rag.revision import current_knowledge_revision, lock_knowledge_revision


MANIFEST = Path(__file__).parent / "fixtures" / "legal_sources" / "manifest.json"


@pytest.fixture
def db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def _invoke(db, monkeypatch, route, *, commit=True):
    if route == "sync":
        return legal_sync.apply_legal_sync(db, MANIFEST)
    spec = load_manifest(MANIFEST)[0]
    raw = (MANIFEST.parent / spec.file).read_bytes()
    monkeypatch.setattr(legal_import, "_civil_code_spec", lambda: spec)
    token = legal_import._create_preview_token(
        source_id=spec.source_id, file_sha256=hashlib.sha256(raw).hexdigest(), user_id=1,
    )
    return legal_import.apply_legal_import(
        db, filename=spec.file, raw_content=raw, extracted_text=raw.decode("utf-8"),
        token=token, user_id=1, commit=commit,
    )


@pytest.mark.parametrize("route", ["sync", "import"])
def test_authoritative_write_locks_revision_before_first_data_mutation_and_after_model(db, monkeypatch, route):
    module = legal_sync if route == "sync" else legal_import
    order = []
    monkeypatch.setattr(retriever.settings, "EMBED_DIM", 2)

    def embed(texts):
        assert order == []
        assert not db.connection().connection.driver_connection.in_transaction
        order.append("model")
        return [[1.0, 0.0] for _ in texts]

    def guarded(session, *, write=False):
        assert order == ["model"]
        assert write is True
        result = lock_knowledge_revision(session, write=write)
        order.append("revision_lock")
        return result

    def before_sql(connection, cursor, statement, parameters, context, executemany):
        sql = statement.strip().upper()
        if sql.startswith(("DELETE ", "INSERT ", "UPDATE ")) and any(
            table in sql for table in ("KNOWLEDGE_CHUNKS", "LEGAL_ARTICLES", "LEGAL_SOURCES")
        ):
            assert "revision_lock" in order, "权威知识写入发生在修订锁之前"
            assert connection.connection.driver_connection.in_transaction
            order.append("knowledge_write")

    monkeypatch.setattr(module, "lock_knowledge_revision", guarded, raising=False)
    monkeypatch.setattr(retriever, "get_embedding_adapter", lambda: SimpleNamespace(embed=embed))
    event.listen(db.get_bind(), "before_cursor_execute", before_sql)
    try:
        _invoke(db, monkeypatch, route)
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", before_sql)
    assert order[:3] == ["model", "revision_lock", "knowledge_write"]
    assert current_knowledge_revision(db) == 1
    assert db.query(KnowledgeChunk).count() == 3


@pytest.mark.parametrize("route", ["sync", "import"])
def test_authoritative_model_failure_does_not_acquire_revision_write_lock(db, monkeypatch, route):
    module = legal_sync if route == "sync" else legal_import
    db.add(KnowledgeChunk(category="rule", source="人工规则", content="保留的合成规则", embedding=""))
    db.commit()
    def unexpected_lock(*args, **kwargs):
        pytest.fail("模型失败前不得取得知识写锁")
    def fail_embed(texts):
        raise LLMError("合成模型临时不可用")
    monkeypatch.setattr(module, "lock_knowledge_revision", unexpected_lock, raising=False)
    monkeypatch.setattr(retriever, "get_embedding_adapter", lambda: SimpleNamespace(embed=fail_embed))
    with pytest.raises(LLMError, match="合成模型临时不可用"):
        _invoke(db, monkeypatch, route)
    assert current_knowledge_revision(db) == 0
    assert db.query(KnowledgeChunk).one().source == "人工规则"


def test_authoritative_import_keeps_lock_and_revision_in_callers_transaction(db, monkeypatch):
    monkeypatch.setattr(retriever.settings, "EMBED_DIM", 2)
    monkeypatch.setattr(retriever, "get_embedding_adapter", lambda: SimpleNamespace(
        embed=lambda texts: [[1.0, 0.0] for _ in texts]))
    _invoke(db, monkeypatch, "import", commit=False)
    assert db.connection().connection.driver_connection.in_transaction
    assert current_knowledge_revision(db) == 1
    db.rollback()
    assert current_knowledge_revision(db) == 0
    assert db.query(KnowledgeChunk).count() == 0


def _seed_correction(db, monkeypatch):
    catalog = [dict(source="合成纠错规则", before="合成旧规则正文", after="合成更正规则正文")]
    monkeypatch.setattr(known_corrections, "correction_catalog", lambda: catalog)
    row = KnowledgeChunk(category="rule", source=catalog[0]["source"], content=catalog[0]["before"],
                         embedding="", scope_mode="global")
    db.add(row)
    db.commit()
    return row.id


@pytest.mark.parametrize("apply", [False, True])
def test_known_correction_locks_before_update_but_preview_remains_read_only(db, monkeypatch, apply):
    _seed_correction(db, monkeypatch)
    locks = []
    def guarded(session, *, write=False):
        assert write is True
        result = lock_knowledge_revision(session, write=True)
        locks.append(result)
        return result
    def before_sql(connection, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("UPDATE KNOWLEDGE_CHUNKS"):
            assert locks, "知识纠错 UPDATE 必须发生在修订锁之后"
    monkeypatch.setattr(known_corrections, "lock_knowledge_revision", guarded, raising=False)
    event.listen(db.get_bind(), "before_cursor_execute", before_sql)
    try:
        changes = known_corrections.correct_known_rules(db, SimpleNamespace(id=1, role="admin"), apply=apply)
    finally:
        event.remove(db.get_bind(), "before_cursor_execute", before_sql)
    assert len(changes) == 1
    assert bool(locks) is apply
    assert current_knowledge_revision(db) == int(apply)


def test_known_correction_log_failure_rolls_back_body_approval_and_revision(db, monkeypatch):
    row_id = _seed_correction(db, monkeypatch)
    def fail_log(*args, **kwargs):
        raise RuntimeError("合成审计日志失败")
    monkeypatch.setattr(known_corrections.audit_log, "record", fail_log)
    with pytest.raises(RuntimeError, match="合成审计日志失败"):
        known_corrections.correct_known_rules(db, SimpleNamespace(id=1, role="admin"), apply=True)
    db.expire_all()
    row = db.get(KnowledgeChunk, row_id)
    assert row.content == "合成旧规则正文"
    assert row.approval_version == 0
    assert current_knowledge_revision(db) == 0
