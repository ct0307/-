"""以真实 SQLite 会话验证导入解析的领取和迟到结果隔离。"""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from threading import Barrier, Event

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.session import Base
from app.models.models import (
    AuditBatch, AuditBatchItem, Contract, ContractParseCache, ImportBatch, ImportBatchItem, User,
)
from app.services.imports.classifier import TypeSuggestion
from app.services.parser.extractor import DocumentParseResult
from app.tasks import import_tasks


@pytest.fixture
def import_case(monkeypatch, tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'claims.sqlite').as_posix()}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(username="claims-legal", password_hash="x", role="legal", department="法务部")
        db.add(user)
        db.flush()
        contract = Contract(
            filename="采购合同.txt", storage_path=str(tmp_path / "source.txt"),
            uploaded_by=user.id, department=user.department, content_sha256="c" * 64,
            elements_json='{"甲方":"原始甲方"}',
        )
        batch = ImportBatch(owner_id=user.id, idempotency_key="claims-case", total=1)
        batch.items.append(ImportBatchItem(filename=contract.filename, contract=contract, status="queued"))
        db.add(batch)
        db.commit()
        item_id, contract_id = batch.items[0].id, contract.id
    # 默认 autoflush=True，确保发布前没有旧 ORM 对象被提前写入。
    monkeypatch.setattr(import_tasks, "SessionLocal", lambda: Session(engine))
    monkeypatch.setattr(
        import_tasks, "classify_contract_type",
        lambda **_: TypeSuggestion("采购合同", 0.99, ["采购"], auto_ready_eligible=True),
    )
    monkeypatch.setattr(
        import_tasks, "extract_document",
        lambda _: DocumentParseResult("甲方：解析甲方。采购设备并交付。", "native"),
    )
    yield engine, item_id, contract_id
    engine.dispose()


@pytest.mark.parametrize("status", [
    "parsing", "failed", "auditing", "reviewing", "ready", "awaiting_confirmation", "deleted", "done",
])
def test_only_queued_import_items_can_be_claimed(import_case, monkeypatch, status):
    engine, item_id, _ = import_case
    with Session(engine) as db:
        item = db.get(ImportBatchItem, item_id)
        item.status = status
        item.attempts = 3
        db.commit()
    monkeypatch.setattr(import_tasks, "extract_document", lambda _: pytest.fail("非排队项不应解析"))

    assert import_tasks.parse_import_item.run(item_id)["status"] == "unchanged"

    with Session(engine) as db:
        item = db.get(ImportBatchItem, item_id)
        assert (item.status, item.attempts) == (status, 3)


@pytest.mark.parametrize("status,deleted", [
    ("auditing", False), ("reviewing", False), ("done", False), ("uploaded", True),
])
def test_queued_item_does_not_claim_active_completed_or_deleted_contract(import_case, monkeypatch, status, deleted):
    engine, item_id, contract_id = import_case
    with Session(engine) as db:
        contract = db.get(Contract, contract_id)
        contract.status = status
        if deleted:
            contract.deleted_at = datetime.now(timezone.utc)
        db.commit()
    monkeypatch.setattr(import_tasks, "extract_document", lambda _: pytest.fail("合同已退出导入解析阶段"))

    assert import_tasks.parse_import_item.run(item_id)["status"] == "unchanged"

    with Session(engine) as db:
        assert db.get(ImportBatchItem, item_id).attempts == 0
        assert db.get(Contract, contract_id).status == status


@pytest.mark.parametrize("status", ["review_required", "failed", "parsed"])
def test_queued_import_does_not_reparse_contract_with_audit_history(import_case, monkeypatch, status):
    engine, item_id, contract_id = import_case
    with Session(engine) as db:
        contract = db.get(Contract, contract_id)
        contract.status = status
        contract.audit_generation = 1
        contract.review_reason = "已有审查结果需保留"
        db.commit()
    monkeypatch.setattr(import_tasks, "extract_document", lambda _: pytest.fail("已有审查代次的合同不得重新导入解析"))

    assert import_tasks.parse_import_item.run(item_id)["status"] == "unchanged"

    with Session(engine) as db:
        assert db.get(ImportBatchItem, item_id).attempts == 0
        contract = db.get(Contract, contract_id)
        assert (contract.status, contract.audit_generation, contract.review_reason) == (status, 1, "已有审查结果需保留")


@pytest.mark.parametrize("audit_status", ["queued", "parsing", "reviewing", "validating"])
def test_queued_import_does_not_claim_contract_with_active_audit_but_lagging_status(import_case, monkeypatch, audit_status):
    engine, item_id, contract_id = import_case
    with Session(engine) as db:
        contract = db.get(Contract, contract_id)
        audit = AuditBatch(owner_id=contract.uploaded_by, department=contract.department,
                           idempotency_key="lagging-audit-state", total=1)
        audit.items.append(AuditBatchItem(contract=contract, filename=contract.filename,
                                         status=audit_status, audit_generation=0))
        db.add(audit)
        db.commit()
    monkeypatch.setattr(import_tasks, "extract_document", lambda _: pytest.fail("有活动审查任务时不得领取导入解析"))

    assert import_tasks.parse_import_item.run(item_id)["status"] == "unchanged"

    with Session(engine) as db:
        assert db.get(ImportBatchItem, item_id).attempts == 0
        assert db.get(Contract, contract_id).status == "uploaded"
        assert db.query(AuditBatchItem).one().status == audit_status


@pytest.mark.parametrize("outcome", ["success", "failure"])
def test_parse_publication_rejects_active_audit_even_when_contract_fields_lag(import_case, monkeypatch, outcome):
    engine, item_id, contract_id = import_case

    def add_active_audit_during_parse(_):
        with Session(engine) as other:
            contract = other.get(Contract, contract_id)
            audit = AuditBatch(owner_id=contract.uploaded_by, department=contract.department,
                               idempotency_key="publish-lagging-audit", total=1)
            audit.items.append(AuditBatchItem(contract=contract, filename=contract.filename,
                                             status="queued", audit_generation=0))
            other.add(audit)
            other.commit()
        if outcome == "failure":
            raise RuntimeError("迟到解析错误")
        return DocumentParseResult("采购设备并交付。", "native")

    monkeypatch.setattr(import_tasks, "extract_document", add_active_audit_during_parse)

    assert import_tasks.parse_import_item.run(item_id)["status"] == "unchanged"

    with Session(engine) as db:
        contract = db.get(Contract, contract_id)
        assert contract.status == "uploaded"
        assert contract.elements_json == '{"甲方":"原始甲方"}'
        assert db.query(ContractParseCache).count() == 0


@pytest.mark.parametrize("outcome", ["success", "failure"])
@pytest.mark.parametrize("interleaving", ["delete", "reviewing", "auditing", "generation", "retry", "completed"])
def test_late_parse_cannot_overwrite_newer_state(import_case, monkeypatch, outcome, interleaving):
    engine, item_id, contract_id = import_case
    expected = {}

    def parse_with_interleaving(_):
        with Session(engine) as other:
            item = other.get(ImportBatchItem, item_id)
            contract = item.contract
            contract.elements_json = '{"甲方":"新的确认甲方"}'
            contract.parse_source = "mixed"
            contract.requires_review = True
            contract.review_reason = "新的业务状态"
            if interleaving == "delete":
                item.status = "deleted"
                contract.deleted_at = datetime.now(timezone.utc)
            elif interleaving in {"reviewing", "auditing"}:
                item.status = interleaving
                contract.status = interleaving
            elif interleaving == "generation":
                contract.audit_generation += 1
            elif interleaving == "retry":
                # 新任务已重新领取；状态仍是 parsing，但 attempts 已换代。
                item.attempts += 1
            else:
                item.status = "done"
                contract.status = "done"
            other.commit()
            expected.update(
                status=item.status, attempts=item.attempts,
                contract_status=contract.status, generation=contract.audit_generation,
                elements=contract.elements_json,
            )
        if outcome == "failure":
            raise RuntimeError("迟到解析错误")
        return DocumentParseResult("甲方：旧解析甲方。采购设备。", "native")

    monkeypatch.setattr(import_tasks, "extract_document", parse_with_interleaving)

    assert import_tasks.parse_import_item.run(item_id)["status"] == "unchanged"

    with Session(engine) as db:
        item = db.get(ImportBatchItem, item_id)
        assert item.status == expected["status"]
        assert item.attempts == expected["attempts"]
        assert item.contract.status == expected["contract_status"]
        assert item.contract.audit_generation == expected["generation"]
        assert item.contract.elements_json == expected["elements"]
        assert item.contract.parse_source == "mixed"
        assert item.contract.requires_review is True
        assert item.contract.review_reason == "新的业务状态"
        assert db.query(ContractParseCache).count() == 0


def test_duplicate_delivery_does_not_run_parser_twice(import_case, monkeypatch):
    _, item_id, _ = import_case
    entered, release = Event(), Event()
    calls = []

    def slow_parse(_):
        calls.append(1)
        if len(calls) == 1:
            entered.set()
            assert release.wait(10), "测试应及时释放解析线程"
        return DocumentParseResult("采购设备并交付。", "native")

    monkeypatch.setattr(import_tasks, "extract_document", slow_parse)
    with ThreadPoolExecutor(max_workers=1) as executor:
        first = executor.submit(import_tasks.parse_import_item.run, item_id)
        try:
            assert entered.wait(10), "首次解析应已领取任务"
            second = import_tasks.parse_import_item.run(item_id)
        finally:
            release.set()
        first_result = first.result(timeout=10)

    assert second["status"] == "unchanged"
    assert first_result["status"] in {"ready", "awaiting_confirmation"}
    assert len(calls) == 1


def test_concurrent_queued_claims_have_one_owner(import_case, monkeypatch):
    engine, item_id, _ = import_case
    both_read_queued = Barrier(2)
    calls = []

    class RacingSession(Session):
        def get(self, entity, ident, **kwargs):
            row = super().get(entity, ident, **kwargs)
            if entity is ImportBatchItem and row is not None and row.status == "queued":
                both_read_queued.wait(timeout=10)
            return row

    def parse_once(_):
        calls.append(1)
        return DocumentParseResult("采购设备并交付。", "native")

    monkeypatch.setattr(import_tasks, "SessionLocal", lambda: RacingSession(engine))
    monkeypatch.setattr(import_tasks, "extract_document", parse_once)
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(import_tasks.parse_import_item.run, item_id) for _ in range(2)]
        results = [future.result(timeout=15) for future in futures]

    assert [result["status"] for result in results].count("unchanged") == 1
    assert all(result["status"] in {"unchanged", "ready", "awaiting_confirmation"} for result in results)
    assert len(calls) == 1
    with Session(engine) as db:
        assert db.get(ImportBatchItem, item_id).attempts == 1


@pytest.mark.parametrize("outcome", ["success", "failure"])
def test_parse_preserves_latest_manual_type_and_date_confirmation(import_case, monkeypatch, outcome):
    engine, item_id, _ = import_case

    def confirm_during_parse(_):
        with Session(engine) as other:
            contract = other.get(ImportBatchItem, item_id).contract
            contract.contract_type = "技术服务合同"
            contract.type_confirmed_by = contract.uploaded_by
            contract.type_confirmed_at = datetime.now(timezone.utc)
            contract.elements_json = json.dumps({
                "sign_date": "2026-11-01", "sign_date_confirmed": True,
                "sign_date_confirmed_by": contract.uploaded_by,
                "sign_date_content_sha256": contract.content_sha256,
            })
            other.commit()
        if outcome == "failure":
            raise RuntimeError("解析失败")
        return DocumentParseResult("签订日期：2020年01月01日。采购设备。", "native")

    monkeypatch.setattr(import_tasks, "extract_document", confirm_during_parse)
    result = import_tasks.parse_import_item.run(item_id)

    with Session(engine) as db:
        contract = db.get(ImportBatchItem, item_id).contract
        assert result["status"] in {"failed", "ready", "awaiting_confirmation"}
        assert contract.contract_type == "技术服务合同"
        assert contract.type_confirmed_at is not None
        elements = json.loads(contract.elements_json)
        assert elements["sign_date"] == "2026-11-01"
        assert elements["sign_date_confirmed"] is True


def test_failed_cache_publication_rolls_back_business_fields_and_cache(import_case, monkeypatch):
    engine, item_id, _ = import_case
    original_save = import_tasks.save_parse_cache

    def fail_after_flush(db, contract, parsed):
        original_save(db, contract, parsed)
        db.flush()
        raise RuntimeError("发布缓存失败")

    monkeypatch.setattr(import_tasks, "save_parse_cache", fail_after_flush)

    assert import_tasks.parse_import_item.run(item_id)["status"] == "failed"

    with Session(engine) as db:
        item = db.get(ImportBatchItem, item_id)
        assert item.status == "failed"
        assert item.contract.status == "failed"
        assert item.contract.suggested_type == ""
        assert item.contract.contract_type == ""
        assert item.contract.type_confidence is None
        assert item.contract.element_evidence_json == "{}"
        assert db.query(ContractParseCache).count() == 0


def test_missing_contract_keeps_normal_failure_behavior(import_case):
    engine, item_id, _ = import_case
    with Session(engine) as db:
        db.get(ImportBatchItem, item_id).contract_id = None
        db.commit()

    assert import_tasks.parse_import_item.run(item_id)["status"] == "failed"

    with Session(engine) as db:
        item = db.get(ImportBatchItem, item_id)
        assert item.attempts == 1
        assert item.error_code == "PARSE_INTERNAL_ERROR"


def test_missing_import_item_is_unchanged(import_case):
    _, item_id, _ = import_case
    assert import_tasks.parse_import_item.run(item_id + 100)["status"] == "unchanged"
