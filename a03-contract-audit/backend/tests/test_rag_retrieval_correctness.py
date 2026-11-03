"""使用内存数据库和假适配器验证检索正确性，不访问真实模型或知识库。"""
from contextlib import nullcontext
from datetime import date
import inspect
import sys
import threading
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.db.session import Base
from app.llm.base import LLMError
from app.models.models import KnowledgeChunk, KnowledgeIndexState
from app.services.audit.claims import AuditClaim
from app.services.rag import retriever
from app.services.rag.query_executor import execute_query_plan
from app.services.rag.query_planner import plan_claim, rewrite_evidence_query


class _EmbeddingAdapter:
    def __init__(self, vectors):
        self.vectors = vectors

    def embed(self, _texts):
        return self.vectors


@pytest.fixture
def retrieval_db(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(retriever, "SessionLocal", factory)
    monkeypatch.setattr(retriever, "get_reranker", lambda: None)
    monkeypatch.setattr(retriever.settings, "EMBED_BACKEND", "api")
    monkeypatch.setattr(retriever.settings, "EMBED_MODEL", "correctness-test")
    monkeypatch.setattr(retriever.settings, "EMBED_DIM", 2)
    retriever._snapshot_store.clear()
    retriever._bm25_cache = None
    with factory() as db:
        db.add(KnowledgeIndexState(id=1, revision=7))
        db.commit()
    try:
        yield engine, factory
    finally:
        retriever._snapshot_store.clear()
        retriever._bm25_cache = None
        engine.dispose()


def _add_chunks(factory, values):
    with factory() as db:
        for index, overrides in enumerate(values, 1):
            db.add(KnowledgeChunk(**{
                "id": index,
                "category": "rule",
                "source": "检索测试规则",
                "content": "酬金",
                "embedding": "",
                "scope_mode": "global",
                **overrides,
            }))
        db.commit()


@pytest.mark.parametrize("size", [1, 2])
@pytest.mark.parametrize("uncached", [False, True])
def test_bm25_keeps_actual_matches_in_small_corpora(retrieval_db, size, uncached):
    _engine, factory = retrieval_db
    _add_chunks(factory, [{"content": "酬金"}, *([{"content": "设备"}] if size == 2 else [])])
    cache_mode = (
        patch.object(
            retriever, "_get_retrieval_snapshot", side_effect=RuntimeError("禁用缓存")
        ) if uncached else nullcontext()
    )
    with cache_mode:
        results = retriever.retrieve("酬金", allow_exact=False)

    assert [item["chunk_id"] for item in results] == [1]
    assert results[0]["retrieval_mode"] == "bm25"


def test_bm25_keeps_match_after_scope_filters_to_one_row(retrieval_db):
    _engine, factory = retrieval_db
    _add_chunks(factory, [
        {"content": "酬金", "category": "rule"},
        {"content": "设备", "category": "law"},
    ])

    results = retriever.retrieve("酬金", categories=["rule"], allow_exact=False)

    assert [item["chunk_id"] for item in results] == [1]


def test_bm25_preserves_regular_ranking_and_excludes_unmatched_terms(retrieval_db):
    _engine, factory = retrieval_db
    _add_chunks(factory, [
        {"content": "酬金 酬金 酬金"},
        {"content": "酬金 设备 安装 调试"},
        {"content": "设备 运输"},
    ])

    results = retriever.retrieve("酬金", allow_exact=False)

    assert [item["chunk_id"] for item in results] == [1, 2]
    assert retriever.retrieve("xyzunmatched", allow_exact=False) == []


def test_legacy_bm25_cache_keeps_index_paired_with_its_document_ids(retrieval_db):
    docs_a = [(1, "酬金", "测试A", "")]
    docs_b = [(2, "设备", "测试B", "")]
    index_a, _ids = retriever._get_bm25_index(docs_a)
    paused = threading.Event()
    release = threading.Event()
    returned = []
    errors = []
    source, start = inspect.getsourcelines(retriever._get_bm25_index)
    cache_return_line = next(
        start + index for index, line in enumerate(source)
        if "return" in line and '"bm25"' in line and '"doc_ids"' in line
    )

    def trace(frame, event, _value):
        if (
            event == "line"
            and frame.f_code is retriever._get_bm25_index.__code__
            and frame.f_lineno == cache_return_line
            and not paused.is_set()
        ):
            paused.set()
            if not release.wait(5):
                raise TimeoutError("BM25 读取线程等待超时")
        return trace

    def read_cached_a():
        sys.settrace(trace)
        try:
            returned.append(retriever._get_bm25_index(docs_a))
        except BaseException as error:
            errors.append(error)
        finally:
            sys.settrace(None)

    reader = threading.Thread(target=read_cached_a)
    reader.start()
    try:
        assert paused.wait(5)
        retriever._get_bm25_index(docs_b)
    finally:
        release.set()
        reader.join(5)

    assert not reader.is_alive() and not errors
    assert returned[0][0] is index_a
    assert returned[0][1] == [1]


def test_explicit_articles_are_separate_exact_queries_and_executor_keeps_each(retrieval_db):
    _engine, factory = retrieval_db
    _add_chunks(factory, [
        {"content": "第五百七十七条 违约责任。", "source": "民法典", "article_number": "第五百七十七条"},
        {"content": "第五百八十五条 违约金。", "source": "民法典", "article_number": "第五百八十五条"},
    ])
    claim = AuditClaim(
        agent="legal", level="high", category="违约责任",
        dimension="breach", quote="依据《民法典》第五百七十七条与《民法典》第五百八十五条；再次引用《民法典》第五百七十七条。",
    )

    plan = plan_claim(claim)

    assert [(query.kind, query.text) for query in plan.queries] == [
        ("exact_reference", "《民法典》第五百七十七条"),
        ("exact_reference", "《民法典》第五百八十五条"),
    ]
    result = execute_query_plan(
        plan,
        search=lambda query: retriever.retrieve(query.text, as_of=date(2026, 1, 1)),
        validate=lambda _sources: SimpleNamespace(status="supported"),
        rewrite=rewrite_evidence_query,
    )
    assert [source["chunk_id"] for source in result.sources] == [1, 2]
    assert [attempt.query_kind for attempt in result.attempts] == ["exact_reference", "exact_reference"]


@pytest.mark.parametrize("separator", ["、", "，", ",", "；", ";", "及", "和", "与", "以及"])
def test_shared_title_articles_are_each_retrieved(retrieval_db, separator):
    _engine, factory = retrieval_db
    _add_chunks(factory, [
        {"content": "第五百七十七条 违约责任。", "source": "民法典", "article_number": "第五百七十七条"},
        {"content": "第五百八十五条 违约金。", "source": "民法典", "article_number": "第五百八十五条"},
    ])
    claim = AuditClaim(
        agent="legal", level="high", category="违约责任", dimension="breach",
        quote=f"依据《民法典》第577条{separator}第585条承担违约责任。",
    )

    plan = plan_claim(claim)

    assert [query.text for query in plan.queries] == ["《民法典》第577条", "《民法典》第585条"]
    result = execute_query_plan(
        plan, search=lambda query: retriever.retrieve(query.text),
        validate=lambda _sources: SimpleNamespace(status="supported"),
        rewrite=rewrite_evidence_query,
    )
    assert [source["chunk_id"] for source in result.sources] == [1, 2]


def test_shared_title_articles_keep_source_binding_and_deduplicate():
    claim = AuditClaim(
        agent="legal", level="high", category="违约责任", dimension="breach",
        quote="依据《甲法》第1条、2条，以及《乙法》第2条、第3条；再次引用《甲法》第2条。",
    )

    plan = plan_claim(claim)

    assert [query.text for query in plan.queries] == [
        "《甲法》第1条", "《甲法》第2条", "《乙法》第2条", "《乙法》第3条",
    ]


def test_shared_title_does_not_bind_following_contract_clause():
    claim = AuditClaim(
        agent="legal", level="high", category="违约责任", dimension="breach",
        quote="依据《民法典》第577条，合同第585条另有约定。第二条属于合同编号。",
    )

    plan = plan_claim(claim)

    assert [query.text for query in plan.queries] == ["《民法典》第577条"]


@pytest.mark.parametrize("schema_version", [None, "legal-v1"])
@pytest.mark.parametrize(
    ("vectors", "expected_code"),
    [
        ([[1.0]], "EMBEDDING_DIMENSION_MISMATCH"),
        ([[1.0, 0.0, 0.0]], "EMBEDDING_DIMENSION_MISMATCH"),
        ([], "EMBEDDING_COUNT_MISMATCH"),
        ([[float("nan"), 0.0]], "EMBEDDING_INVALID_VECTOR"),
        ([[float("inf"), 0.0]], "EMBEDDING_INVALID_VECTOR"),
        ([["bad", 0.0]], "EMBEDDING_INVALID_VECTOR"),
        ([[]], "EMBEDDING_INVALID_VECTOR"),
    ],
)
def test_prepare_documents_rejects_invalid_output_as_nonretryable(
    retrieval_db, monkeypatch, schema_version, vectors, expected_code,
):
    monkeypatch.setattr(retriever, "get_embedding_adapter", lambda: _EmbeddingAdapter(vectors))
    chunk = {"content": "酬金规则", "scope_mode": "global"}
    if schema_version:
        chunk["chunk_schema_version"] = schema_version

    with pytest.raises(LLMError) as caught:
        retriever.prepare_documents([chunk])

    assert caught.value.code == expected_code
    assert caught.value.retryable is False


def test_prepare_documents_rejects_mixed_dimensions_as_nonretryable(retrieval_db, monkeypatch):
    monkeypatch.setattr(retriever, "get_embedding_adapter", lambda: _EmbeddingAdapter([[1.0, 0.0], [1.0]]))

    with pytest.raises(LLMError) as caught:
        retriever.prepare_documents([{"content": "酬金"}, {"content": "设备"}])

    assert caught.value.code == "EMBEDDING_DIMENSION_MISMATCH"
    assert caught.value.retryable is False


def test_prepare_documents_keeps_valid_plain_and_legal_vectors(retrieval_db, monkeypatch):
    monkeypatch.setattr(retriever, "get_embedding_adapter", lambda: _EmbeddingAdapter([[1.0, 0.0], [0.0, 1.0]]))

    rows = retriever.prepare_documents([
        {"content": "普通切片"},
        {"content": "结构化切片", "chunk_schema_version": "legal-v1"},
    ])

    assert [row.embedding_dimension for row in rows] == [2, 2]
    assert rows[0].embedding_signature is None
    assert rows[1].embedding_signature


def test_programmatic_index_locks_revision_before_postgresql_autoflush(
    retrieval_db, monkeypatch,
):
    engine, factory = retrieval_db
    operations = []
    # 仅在内存 SQLite 上执行 PostgreSQL helper 分支以检查 autoflush 顺序，非 PG 实测。
    monkeypatch.setattr(engine.dialect, "name", "postgresql")

    @event.listens_for(engine, "before_cursor_execute")
    def record_insert(_connection, _cursor, statement, *_args):
        if statement.lstrip().upper().startswith("INSERT"):
            operations.append(statement.lstrip().upper())

    with factory() as db:
        def embed_before_transaction(texts):
            assert not db.in_transaction()
            operations.append("EMBEDDING")
            return [[1.0, 0.0] for _ in texts]

        monkeypatch.setattr(
            retriever, "get_embedding_adapter",
            lambda: SimpleNamespace(embed=embed_before_transaction),
        )
        assert retriever.index_documents([
            {"category": "rule", "content": "酬金", "scope_mode": "global"},
        ], db=db) == 1

    assert operations[0] == "EMBEDDING"
    assert operations[1].startswith("INSERT INTO KNOWLEDGE_INDEX_STATE")
    assert any(sql.startswith("INSERT INTO KNOWLEDGE_CHUNKS") for sql in operations)


@pytest.mark.parametrize("capture_mode", ["bound", "cached"])
def test_capture_uses_bound_database_and_builds_after_sqlite_read_transaction(
    retrieval_db, monkeypatch, capture_mode,
):
    engine, factory = retrieval_db
    _add_chunks(factory, [{"content": "旧酬金规则"}])
    capture = getattr(retriever, "capture_retrieval_snapshot", None)
    assert callable(capture), "审查入口需要显式捕获一致快照"
    assert "snapshot" in inspect.signature(retriever.retrieve).parameters
    physical_connections = []
    read_transaction_states = []

    @event.listens_for(engine, "before_cursor_execute")
    def record_read_transaction(connection, _cursor, statement, *_args):
        if statement.lstrip().upper().startswith("SELECT") and "knowledge_chunks" in statement:
            physical = connection.connection.driver_connection
            physical_connections.append(physical)
            read_transaction_states.append(physical.in_transaction)

    tokenize = retriever._tokenize

    def tokenize_after_read_transaction(text):
        assert physical_connections and not physical_connections[-1].in_transaction
        return tokenize(text)

    monkeypatch.setattr(retriever, "_tokenize", tokenize_after_read_transaction)
    if capture_mode == "bound":
        monkeypatch.setattr(
            retriever, "SessionLocal", lambda: pytest.fail("显式db必须使用自己的bind")
        )
        with factory() as db:
            snapshot = capture(db)
    else:
        snapshot = retriever._get_retrieval_snapshot()

    assert read_transaction_states == [True]
    assert snapshot.revision == 7
    assert snapshot.docs[0][1] == "旧酬金规则"
    with factory() as db:
        db.get(KnowledgeChunk, 1).content = "新设备规则"
        db.get(KnowledgeIndexState, 1).revision = 8
        db.commit()
    with patch.object(retriever, "_get_retrieval_snapshot", side_effect=AssertionError("固定快照不得重读")):
        results = retriever.retrieve("酬金", snapshot=snapshot, allow_exact=False)

    assert results[0]["content"] == "旧酬金规则"
    assert snapshot.vector_matrix.flags.writeable is False
