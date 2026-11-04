"""现场演示的导入派发恢复和审查状态保护回归。"""
from io import BytesIO
from unittest.mock import Mock

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.v1.endpoints import imports
from app.core.config import settings
from app.db.session import Base
from app.models.models import AuditBatch, AuditBatchItem, Contract, ImportBatchItem, User
from app.schemas.import_batch import ConfirmImportItem


@pytest.fixture
def inbox(monkeypatch, tmp_path):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(settings, "STORAGE_DIR", str(tmp_path))
    with Session(engine) as db:
        user = User(username="现场隔离账号", password_hash="unused", role="admin", department="合成部门")
        db.add(user)
        db.commit()
        yield db, user
    engine.dispose()


def _upload():
    return UploadFile(filename="合成合同.txt", file=BytesIO("仅用于隔离测试的合同。".encode()))


def _create(inbox, key="defense-import-key"):
    db, user = inbox
    return imports.create_import([_upload()], key, user.department, db, user)


def test_create_dispatch_failure_is_visible_and_can_be_retried(inbox, monkeypatch):
    dispatch = Mock(side_effect=RuntimeError("内部地址和堆栈不应展示"))
    monkeypatch.setattr(imports, "_dispatch_import_item", dispatch)
    first = _create(inbox)
    assert first.items[0].status == "failed"
    assert first.items[0].error_code == "DISPATCH_PENDING"
    assert first.items[0].retryable is True
    assert "内部地址" not in first.items[0].error_message
    assert _create(inbox).id == first.id
    assert dispatch.call_count == 1
    monkeypatch.setattr(imports, "_dispatch_import_item", lambda _: "local-import:retry")
    db, user = inbox
    retried = imports.retry_item(first.id, first.items[0].id, db, user)
    assert retried.status == "queued"
    assert retried.error_code is None


def test_retry_dispatch_failure_remains_visible_and_retryable(inbox, monkeypatch):
    monkeypatch.setattr(imports, "_dispatch_import_item", lambda _: "local-import:first")
    first = _create(inbox)
    db, user = inbox
    item = db.get(ImportBatchItem, first.items[0].id)
    item.status = "failed"
    item.error_code = "PARSE_INTERNAL_ERROR"
    db.commit()
    monkeypatch.setattr(imports, "_dispatch_import_item", Mock(side_effect=RuntimeError("合成派发失败")))
    retried = imports.retry_item(first.id, item.id, db, user)
    assert retried.status == "failed"
    assert retried.error_code == "DISPATCH_PENDING"
    assert retried.retryable is True


def test_old_queued_dispatch_failure_can_be_retried(inbox, monkeypatch):
    monkeypatch.setattr(imports, "_dispatch_import_item", lambda _: "local-import:first")
    first = _create(inbox)
    db, user = inbox
    item = db.get(ImportBatchItem, first.items[0].id)
    item.error_code = "DISPATCH_PENDING"
    db.commit()
    refreshed = imports.get_import(first.id, db, user)
    assert refreshed.items[0].status == "failed"
    assert refreshed.items[0].retryable is True
    assert refreshed.status == "needs_attention"
    assert refreshed.failed == 1
    result = imports.retry_item(first.id, item.id, db, user)
    assert result.status == "queued"
    assert result.error_code is None


def test_append_dispatch_failure_does_not_lose_retry(inbox, monkeypatch):
    monkeypatch.setattr(imports, "_dispatch_import_item", lambda _: "local-import:first")
    first = _create(inbox)
    monkeypatch.setattr(imports, "_dispatch_import_item", Mock(side_effect=RuntimeError("合成派发失败")))
    db, user = inbox
    result = imports.append_import_items(
        first.id,
        [UploadFile(filename="另一个合成合同.txt", file=BytesIO("合成材料".encode()))],
        "defense-append-key", db, user,
    )
    assert result.items[0].status == "queued"
    assert result.items[1].status == "failed"
    assert result.items[1].retryable is True


def test_ambiguous_dispatch_error_cannot_reset_an_already_claimed_item(inbox, monkeypatch):
    monkeypatch.setattr(imports, "_dispatch_import_item", lambda _: "local-import:first")
    first = _create(inbox)
    db, _user = inbox
    item = db.get(ImportBatchItem, first.items[0].id)

    def delivered_then_failed(item_id):
        with Session(db.get_bind()) as worker:
            claimed = worker.get(ImportBatchItem, item_id)
            claimed.status = "parsing"
            claimed.attempts += 1
            worker.commit()
        raise RuntimeError("消息已送达但回执失败")

    monkeypatch.setattr(imports, "_dispatch_import_item", delivered_then_failed)
    imports._dispatch_with_recovery(db, item)
    db.expire_all()
    assert db.get(ImportBatchItem, item.id).status == "parsing"
    assert db.get(ImportBatchItem, item.id).attempts == 1


@pytest.mark.parametrize("contract_status", ["queued", "parsing", "reviewing", "validating", "auditing", "done"])
def test_confirmation_cannot_change_contract_after_audit_started(inbox, monkeypatch, contract_status):
    monkeypatch.setattr(imports, "_dispatch_import_item", lambda _: "local-import:first")
    first = _create(inbox)
    db, user = inbox
    item = db.get(ImportBatchItem, first.items[0].id)
    item.status = "ready"
    contract = item.contract
    contract.status = contract_status
    contract.audit_generation = 7
    contract.contract_type = "采购合同"
    db.commit()
    with pytest.raises(HTTPException) as caught:
        imports.confirm_item(first.id, item.id, ConfirmImportItem(contract_type="租赁合同", department="另一合成部门"), db, user)
    assert caught.value.status_code == 409
    db.expire_all()
    assert db.get(Contract, contract.id).contract_type == "采购合同"
    assert db.get(Contract, contract.id).department == "合成部门"


def test_confirmation_checks_active_job_even_if_contract_status_is_stale(inbox, monkeypatch):
    monkeypatch.setattr(imports, "_dispatch_import_item", lambda _: "local-import:first")
    first = _create(inbox)
    db, user = inbox
    item = db.get(ImportBatchItem, first.items[0].id)
    item.status = "ready"
    item.contract.status = "parsed"
    batch = AuditBatch(owner_id=user.id, department=user.department, idempotency_key="active-audit-key")
    batch.items.append(AuditBatchItem(contract_id=item.contract_id, filename=item.filename, status="queued"))
    db.add(batch)
    db.commit()
    with pytest.raises(HTTPException) as caught:
        imports.confirm_item(first.id, item.id, ConfirmImportItem(contract_type="租赁合同", department=user.department), db, user)
    assert caught.value.status_code == 409
