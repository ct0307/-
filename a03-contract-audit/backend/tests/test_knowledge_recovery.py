import asyncio
import hashlib
import json
from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, UploadFile
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.v1.endpoints import knowledge
from app.core.config import settings
from app.db.session import Base
from app.llm.base import LLMError
from app.models.models import AuditLog, KnowledgeChunk
from app.schemas.contract import KnowledgeImport
from app.services.rag import retriever
from app.services.rag.revision import current_knowledge_revision


TEXT = "付款审批必须经采购及财务共同确认，合同中应当明确付款条件和审批流程。"
OTHER = "合同履行期间如发生重要变更，双方应当通过书面文件确认调整内容和责任。"
ADMIN = SimpleNamespace(id=1, role="admin")


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(settings, "EMBED_DIM", 3)
    monkeypatch.setattr(settings, "EMBED_BACKEND", "local")
    monkeypatch.setattr(settings, "LOCAL_EMBED_MODEL", "fake-model")
    with Session(engine) as session:
        yield session
    engine.dispose()


def adapter(monkeypatch, callback=None):
    def embed(texts):
        if callback:
            callback(texts)
        return [[0.2, 0.3, 0.5] for _ in texts]
    monkeypatch.setattr(retriever, "get_embedding_adapter", lambda: SimpleNamespace(embed=embed))


def seed(db, **values):
    row = KnowledgeChunk(category="rule", source="rules.txt", content=TEXT,
                         scope_mode="unclassified", embedding="", **values)
    db.add(row)
    db.commit()
    return row


def manual(db, content=TEXT):
    return knowledge.import_knowledge(KnowledgeImport(category="rule", source="rules.txt",
        content=content, scope_mode="global"), db=db, user=ADMIN)


@pytest.mark.parametrize("file_import", [False, True])
def test_duplicate_import_reports_saved_scope_instead_of_requested_scope(db, monkeypatch, file_import):
    row = seed(db)
    adapter(monkeypatch)
    if file_import:
        result = asyncio.run(knowledge.import_knowledge_file(
            file=UploadFile(filename="rules.txt", file=BytesIO(TEXT.encode())),
            category="rule", overwrite=False, scope_mode="global",
            applicable_contract_types="[]", applicable_dimensions="[]", db=db, user=ADMIN))
    else:
        result = manual(db)
    assert result["imported_chunks"] == 0
    assert result["skipped_duplicates"] == 1
    assert result["scope_mode"] == "unclassified"
    assert result["retrievable"] is False
    assert result["scope_warning"]
    assert result["duplicate_scope_counts"]["unclassified"] == 1
    assert db.get(KnowledgeChunk, row.id).scope_mode == "unclassified"


@pytest.mark.parametrize("file_import", [False, True])
def test_mixed_new_and_duplicate_import_reports_actual_states(db, monkeypatch, file_import):
    seed(db)
    adapter(monkeypatch)
    content = TEXT + "\n\n" + OTHER
    if file_import:
        result = asyncio.run(knowledge.import_knowledge_file(
            file=UploadFile(filename="rules.txt", file=BytesIO(content.encode())),
            category="rule", overwrite=False, scope_mode="global",
            applicable_contract_types="[]", applicable_dimensions="[]", db=db, user=ADMIN))
    else:
        result = manual(db, content)
    assert result["scope_mode"] == "mixed"
    assert result["scope_counts"] == {"global": 1, "scoped": 0, "unclassified": 1}
    assert result["imported_scope_counts"]["global"] == 1
    assert result["duplicate_scope_counts"]["unclassified"] == 1
    assert result["embedding_status"] == "partial"
    assert result["embedding_counts"]["ready"] == 1
    assert result["embedding_counts"]["missing"] == 1


def test_temporary_failure_import_then_explicit_repair_is_idempotent(db, monkeypatch):
    def unavailable(_):
        raise LLMError("模型暂不可用")
    monkeypatch.setattr(retriever, "get_embedding_adapter", lambda: SimpleNamespace(embed=unavailable))
    result = manual(db)
    assert result["embedding_status"] == "bm25_only"
    assert result["index_warning"]
    row = db.query(KnowledgeChunk).one()
    before = (row.id, row.content, row.trust_status, row.approval_version)
    adapter(monkeypatch)
    repaired = knowledge.repair_knowledge_embeddings(knowledge.KnowledgeEmbeddingRepair(ids=[row.id]), db, ADMIN)
    assert repaired["repaired"] == 1
    db.refresh(row)
    assert (row.id, row.content, row.trust_status, row.approval_version) == before
    assert json.loads(row.embedding) == [0.2, 0.3, 0.5]
    assert current_knowledge_revision(db) == 2
    def should_not_embed(_):
        pytest.fail("有效向量不应重复生成")
    adapter(monkeypatch, should_not_embed)
    again = knowledge.repair_knowledge_embeddings(knowledge.KnowledgeEmbeddingRepair(ids=[row.id]), db, ADMIN)
    assert again["repaired"] == 0
    assert again["skipped_valid"] == 1
    assert current_knowledge_revision(db) == 2


def test_repair_requires_bounded_selector_and_admin(db):
    with pytest.raises(ValidationError):
        knowledge.KnowledgeEmbeddingRepair()
    with pytest.raises(ValidationError):
        knowledge.KnowledgeEmbeddingRepair(source="rules.txt", batch_size=101)
    with pytest.raises(ValidationError):
        knowledge.KnowledgeEmbeddingRepair(ids=[1], source="rules.txt")
    with pytest.raises(HTTPException) as error:
        knowledge.repair_knowledge_embeddings(knowledge.KnowledgeEmbeddingRepair(ids=[1]), db,
                                               SimpleNamespace(id=2, role="legal"))
    assert error.value.status_code == 403


@pytest.mark.parametrize("file_import", [False, True])
def test_permanent_embedding_error_rejects_import_without_writes(db, monkeypatch, file_import):
    def invalid(_):
        raise LLMError("向量维度错误", code="EMBEDDING_DIMENSION_MISMATCH", retryable=False)
    monkeypatch.setattr(retriever, "get_embedding_adapter", lambda: SimpleNamespace(embed=invalid))
    with pytest.raises(HTTPException) as error:
        if file_import:
            asyncio.run(knowledge.import_knowledge_file(
                file=UploadFile(filename="rules.txt", file=BytesIO(TEXT.encode())),
                category="rule", overwrite=False, scope_mode="global",
                applicable_contract_types="[]", applicable_dimensions="[]", db=db, user=ADMIN))
        else:
            manual(db)
    assert error.value.status_code == 422
    assert error.value.detail["code"] == "EMBEDDING_DIMENSION_MISMATCH"
    assert db.query(KnowledgeChunk).count() == 0
    assert current_knowledge_revision(db) == 0


def test_repair_skips_body_changed_during_model_call(db, monkeypatch):
    row_id = seed(db).id
    def change_body(_):
        with Session(db.get_bind()) as concurrent:
            concurrent.query(KnowledgeChunk).filter_by(id=row_id).update({"content": OTHER})
            concurrent.commit()
    adapter(monkeypatch, change_body)
    result = knowledge.repair_knowledge_embeddings(knowledge.KnowledgeEmbeddingRepair(ids=[row_id]), db, ADMIN)
    assert result["repaired"] == 0
    assert result["skipped_changed"] == 1
    db.expire_all()
    assert db.get(KnowledgeChunk, row_id).content == OTHER
    assert db.get(KnowledgeChunk, row_id).embedding == ""


def test_repair_invalid_dimension_preserves_existing_state(db, monkeypatch):
    row_id = seed(db).id
    monkeypatch.setattr(retriever, "get_embedding_adapter",
                        lambda: SimpleNamespace(embed=lambda _: [[0.1, 0.9]]))
    with pytest.raises(HTTPException) as error:
        knowledge.repair_knowledge_embeddings(knowledge.KnowledgeEmbeddingRepair(ids=[row_id]), db, ADMIN)
    assert error.value.status_code == 422
    assert db.get(KnowledgeChunk, row_id).embedding == ""
    assert current_knowledge_revision(db) == 0
    assert db.query(AuditLog).count() == 0


def test_repair_audit_failure_rolls_back_vectors_and_revision(db, monkeypatch):
    row_id = seed(db).id
    adapter(monkeypatch)
    def fail(*args, **kwargs):
        raise RuntimeError("日志失败")
    monkeypatch.setattr(knowledge.audit_log, "record", fail)
    with pytest.raises(RuntimeError, match="日志失败"):
        knowledge.repair_knowledge_embeddings(knowledge.KnowledgeEmbeddingRepair(ids=[row_id]), db, ADMIN)
    assert db.get(KnowledgeChunk, row_id).embedding == ""
    assert current_knowledge_revision(db) == 0
    assert db.query(AuditLog).count() == 0


def test_scope_update_is_explicit_cas_and_invalidates_internal_approval(db):
    row = seed(db, trust_status="approved_internal", approval_version=4,
               approved_by=1, approved_content_hash="old-approval")
    result = knowledge.update_knowledge_scope(row.id, knowledge.KnowledgeScopeUpdate(
        scope_mode="global", expected_version=4, reason="补充已确认适用范围"), db, ADMIN)
    assert result["scope_mode"] == "global"
    assert result["approval_version"] == 5
    assert result["trust_status"] == "unverified"
    db.refresh(row)
    assert row.approved_content_hash == ""
    assert row.approved_by is None
    assert current_knowledge_revision(db) == 1
    assert db.query(AuditLog).filter_by(action="update_knowledge_scope").count() == 1
    with pytest.raises(HTTPException) as conflict:
        knowledge.update_knowledge_scope(row.id, knowledge.KnowledgeScopeUpdate(
            scope_mode="unclassified", expected_version=4, reason="使用过期版本"), db, ADMIN)
    assert conflict.value.status_code == 409
    assert db.get(KnowledgeChunk, row.id).scope_mode == "global"


def test_scope_update_rejects_nonadmin_and_authoritative_source(db):
    row = seed(db, legal_article_id=1, trust_status="verified_authoritative")
    payload = knowledge.KnowledgeScopeUpdate(scope_mode="global", expected_version=0, reason="测试作用域调整")
    with pytest.raises(HTTPException) as forbidden:
        knowledge.update_knowledge_scope(row.id, payload, db, SimpleNamespace(id=2, role="legal"))
    assert forbidden.value.status_code == 403
    with pytest.raises(HTTPException) as protected:
        knowledge.update_knowledge_scope(row.id, payload, db, ADMIN)
    assert protected.value.status_code == 409
    assert db.query(AuditLog).count() == 0


def test_scope_update_audit_failure_rolls_back_all_changes(db, monkeypatch):
    row_id = seed(db).id
    def fail(*args, **kwargs):
        raise RuntimeError("日志失败")
    monkeypatch.setattr(knowledge.audit_log, "record", fail)
    with pytest.raises(RuntimeError, match="日志失败"):
        knowledge.update_knowledge_scope(row_id, knowledge.KnowledgeScopeUpdate(
            scope_mode="global", expected_version=0, reason="明确作用域"), db, ADMIN)
    assert db.get(KnowledgeChunk, row_id).scope_mode == "unclassified"
    assert db.get(KnowledgeChunk, row_id).approval_version == 0
    assert current_knowledge_revision(db) == 0


@pytest.mark.parametrize("stored_vector,stored_model", [("[NaN, 0, 1]", "fake-model"),
                                                       ("[0.2, 0.3, 0.5]", "old-model")])
def test_repair_recovers_invalid_and_previous_model_vectors(db, monkeypatch, stored_vector, stored_model):
    row = seed(db, embedding_model=stored_model, embedding_dimension=3,
               content_hash=hashlib.sha256(TEXT.encode()).hexdigest())
    row.embedding = stored_vector
    db.commit()
    adapter(monkeypatch)
    result = knowledge.repair_knowledge_embeddings(knowledge.KnowledgeEmbeddingRepair(ids=[row.id]), db, ADMIN)
    assert result["repaired"] == 1
    db.refresh(row)
    assert row.embedding_model == "fake-model"
    assert json.loads(row.embedding) == [0.2, 0.3, 0.5]


def test_valid_authoritative_vectors_are_preserved_and_structured_repair_uses_retrieval_text(db, monkeypatch):
    retrieval_text = "中华人民共和国民法典 第五百八十五条 " + TEXT
    schema_version = "legal-test-v1"
    signature = retriever.embedding_signature(backend="local", model="fake-model", dimension=3,
        normalization=retriever._configured_normalization(), chunk_schema_version=schema_version)
    valid = seed(db, legal_article_id=1, trust_status="verified_authoritative",
                 approval_version=7, retrieval_text=retrieval_text,
                 chunk_schema_version=schema_version, embedding_signature=signature,
                 embedding_model="fake-model", embedding_dimension=3,
                 content_hash=hashlib.sha256(retrieval_text.encode()).hexdigest())
    valid.embedding = "[0.7, 0.2, 0.1]"
    broken = KnowledgeChunk(category="law", source="rules.txt", content=OTHER,
        retrieval_text=retrieval_text, chunk_schema_version=schema_version, embedding="",
        legal_article_id=2, trust_status="verified_authoritative", approval_version=9,
        scope_mode="global")
    db.add(broken)
    db.commit()
    old_vector = valid.embedding
    captured = []
    adapter(monkeypatch, lambda texts: captured.extend(texts))
    result = knowledge.repair_knowledge_embeddings(knowledge.KnowledgeEmbeddingRepair(
        ids=[valid.id, broken.id]), db, ADMIN)
    assert result["repaired"] == result["skipped_valid"] == 1
    assert captured == [retrieval_text]
    db.refresh(valid)
    db.refresh(broken)
    assert valid.embedding == old_vector
    assert valid.approval_version == 7
    assert broken.embedding_signature == signature
    assert broken.content_hash == hashlib.sha256(retrieval_text.encode()).hexdigest()
    assert broken.trust_status == "verified_authoritative"
    assert broken.approval_version == 9
    assert broken.content == OTHER


def test_source_repair_has_cursor_and_never_touches_other_sources(db, monkeypatch):
    first = seed(db)
    second = KnowledgeChunk(category="rule", source="rules.txt", content=OTHER, embedding="")
    other = KnowledgeChunk(category="rule", source="untouched.txt", content=OTHER, embedding="")
    db.add_all([second, other])
    db.commit()
    first_id, second_id, other_id = first.id, second.id, other.id
    adapter(monkeypatch)
    result = knowledge.repair_knowledge_embeddings(knowledge.KnowledgeEmbeddingRepair(
        source="rules.txt", batch_size=1), db, ADMIN)
    assert result["inspected"] == result["repaired"] == 1
    assert result["next_after_id"] == first_id
    assert result["has_more"] is True
    following = knowledge.repair_knowledge_embeddings(knowledge.KnowledgeEmbeddingRepair(
        source="rules.txt", batch_size=1, after_id=result["next_after_id"]), db, ADMIN)
    assert following["next_after_id"] == second_id
    assert following["repaired"] == 1
    assert following["has_more"] is False
    assert db.get(KnowledgeChunk, other_id).embedding == ""


def test_repair_skips_embedding_changed_by_another_repair(db, monkeypatch):
    row_id = seed(db).id
    def concurrent_repair(_):
        with Session(db.get_bind()) as concurrent:
            concurrent.query(KnowledgeChunk).filter_by(id=row_id).update({
                "embedding": "[0.6, 0.3, 0.1]", "embedding_model": "another-model"})
            concurrent.commit()
    adapter(monkeypatch, concurrent_repair)
    result = knowledge.repair_knowledge_embeddings(knowledge.KnowledgeEmbeddingRepair(ids=[row_id]), db, ADMIN)
    assert result["skipped_changed"] == 1
    assert result["repaired"] == 0
    assert db.get(KnowledgeChunk, row_id).embedding_model == "another-model"


def test_duplicate_with_invalid_saved_scoped_targets_remains_unretrievable(db, monkeypatch):
    row = seed(db)
    row.scope_mode = "scoped"
    db.commit()
    adapter(monkeypatch)
    result = manual(db)
    assert result["scope_mode"] == "scoped"
    assert result["retrievable"] is False
    assert result["scope_warning"]


def test_embedding_repair_preserves_invalid_legacy_scope_and_approval_metadata(db, monkeypatch):
    row = seed(db, trust_status="approved_internal", approval_version=4,
               approved_content_hash="original-approval", approved_by=1)
    row.scope_mode = "scoped"
    db.commit()
    row_id = row.id
    adapter(monkeypatch)
    result = knowledge.repair_knowledge_embeddings(knowledge.KnowledgeEmbeddingRepair(ids=[row_id]), db, ADMIN)
    assert result["repaired"] == 1
    db.refresh(row)
    assert row.scope_mode == "scoped"
    assert row.applicable_contract_types == row.applicable_dimensions == "[]"
    assert row.trust_status == "approved_internal"
    assert row.approval_version == 4
    assert row.approved_content_hash == "original-approval"
    assert row.approved_by == 1


def test_embedding_repair_rejects_ids_that_cannot_fit_in_requested_batch():
    with pytest.raises(ValidationError, match="batch_size"):
        knowledge.KnowledgeEmbeddingRepair(ids=[1, 2], batch_size=1)


@pytest.mark.parametrize("code,retryable,http_status", [
    ("EMBEDDING_DIMENSION_MISMATCH", False, 422),
    ("MODEL_UNAVAILABLE", True, 503),
])
def test_authoritative_apply_preserves_embedding_error_code_and_rolls_back(
    db, monkeypatch, code, retryable, http_status,
):
    message = "合成权威导入向量错误"
    def fail_apply(session, **kwargs):
        session.add(KnowledgeChunk(category="law", source="合成法源", content=TEXT, embedding=""))
        session.flush()
        raise LLMError(message, code=code, retryable=retryable)
    monkeypatch.setattr(knowledge, "apply_legal_import", fail_apply)
    with pytest.raises(HTTPException) as error:
        asyncio.run(knowledge.apply_legal_source(
            file=UploadFile(filename="合成法源.txt", file=BytesIO(TEXT.encode())),
            token="synthetic-token", db=db, user=ADMIN,
        ))
    assert error.value.status_code == http_status
    assert error.value.detail == {"code": code, "message": message}
    assert db.query(KnowledgeChunk).count() == 0
    assert db.query(AuditLog).count() == 0
    assert current_knowledge_revision(db) == 0
