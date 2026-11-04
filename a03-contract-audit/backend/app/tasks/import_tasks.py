"""合同导入解析任务。"""

import json
from dataclasses import dataclass

from sqlalchemy import exists

from app.core.config import settings
from app.core.logging import get_logger
from app.db.session import SessionLocal
from app.models.models import AuditBatchItem, Contract, ImportBatchItem, LookupItem
from app.services.audit.runner import apply_parse_quality
from app.services.batch.service import ACTIVE_AUDIT_ITEM_STATUSES
from app.services.imports.classifier import classify_contract_type
from app.services.imports.errors import parse_failure
from app.services.imports.service import summarize_import, target_status
from app.services.imports.type_profiles import load_type_profiles
from app.services.parser.elements import (
    element_evidence_payload,
    extract_element_result,
    legacy_element_values,
    merge_element_review,
)
from app.services.parser.extractor import extract_document
from app.services.parser.cache import save_parse_cache
from app.services.sign_date import merge_confirmed_sign_date
from app.tasks.celery_app import celery_app

log = get_logger("imports")


@dataclass(frozen=True)
class _ParseClaim:
    item_id: int
    contract_id: int | None
    attempts: int
    generation: int | None
    filename: str
    storage_path: str | None
    content_sha256: str | None


def _contract_fence(claim: _ParseClaim):
    active_audit = exists().where(
        AuditBatchItem.contract_id == Contract.id,
        AuditBatchItem.status.in_(ACTIVE_AUDIT_ITEM_STATUSES),
    )
    return (
        Contract.id == claim.contract_id,
        Contract.audit_generation == claim.generation,
        # 导入解析仅属于尚未进入审查的草稿；不能将已有代次当作新基线。
        Contract.audit_generation == 0,
        Contract.deleted_at.is_(None),
        Contract.status.in_(("uploaded", "parsed", "review_required", "failed")),
        Contract.storage_path == claim.storage_path,
        Contract.content_sha256 == claim.content_sha256,
        ~active_audit,
    )


def _claim_import_item(item_id: int) -> _ParseClaim | None:
    with SessionLocal() as db:
        item = db.get(ImportBatchItem, item_id)
        if item is None or item.status != "queued":
            return None
        contract = item.contract
        claim = _ParseClaim(
            item_id=item.id, contract_id=item.contract_id, attempts=item.attempts + 1,
            generation=contract.audit_generation if contract else None,
            filename=item.filename, storage_path=contract.storage_path if contract else None,
            content_sha256=contract.content_sha256 if contract else None,
        )
        # 合同先于导入项加锁；条件 UPDATE 在 SQLite 中也生效。
        if contract is not None and db.query(Contract).filter(*_contract_fence(claim)).update(
            {Contract.audit_generation: Contract.audit_generation}, synchronize_session=False,
        ) != 1:
            db.rollback()
            return None
        acquired = db.query(ImportBatchItem).filter(
            ImportBatchItem.id == item_id,
            ImportBatchItem.contract_id == claim.contract_id,
            ImportBatchItem.status == "queued",
            ImportBatchItem.attempts == claim.attempts - 1,
        ).update({
            ImportBatchItem.status: "parsing",
            ImportBatchItem.attempts: ImportBatchItem.attempts + 1,
        }, synchronize_session=False)
        if acquired != 1:
            db.rollback()
            return None
        db.commit()
        return claim


def _publication_item(db, claim: _ParseClaim) -> ImportBatchItem | None:
    ownership = (
        ImportBatchItem.id == claim.item_id,
        ImportBatchItem.contract_id == claim.contract_id,
        ImportBatchItem.status == "parsing",
        ImportBatchItem.attempts == claim.attempts,
    )
    # 使用全新 Session，业务字段在两个 CAS 成功之前均不修改，避免 autoflush
    # 把旧结果写入已删除、已换代或已被审查任务领取的合同。
    if claim.generation is not None:
        locked = db.query(Contract).filter(
            *_contract_fence(claim), exists().where(*ownership),
        ).update({Contract.audit_generation: Contract.audit_generation}, synchronize_session=False)
        if locked != 1:
            db.rollback()
            return None
    acquired = db.query(ImportBatchItem).filter(*ownership).update(
        {ImportBatchItem.status: ImportBatchItem.status}, synchronize_session=False,
    )
    if acquired != 1:
        db.rollback()
        return None
    return db.get(ImportBatchItem, claim.item_id)


def refresh_import_batch(batch) -> None:
    summary = summarize_import([item.status for item in batch.items])
    batch.total = summary.total
    batch.ready = summary.ready
    batch.failed = summary.failed
    batch.status = summary.status


@celery_app.task(name="import.parse_item")
def parse_import_item(item_id: int) -> dict:
    claim = _claim_import_item(item_id)
    if claim is None:
        return {"item_id": item_id, "status": "unchanged"}
    try:
        if claim.storage_path is None:
            raise ValueError("合同记录不存在")
        # 仅提取不可变规则数据；文件解析、要素提取和分类均在写锁外执行。
        with SessionLocal() as db:
            available = [
                row.value
                for row in db.query(LookupItem)
                .filter(LookupItem.category == "contract_type")
                .order_by(LookupItem.sort_order, LookupItem.id)
                .all()
            ]
            profiles = load_type_profiles(db, available)
        parsed = extract_document(claim.storage_path)
        element_result = extract_element_result(parsed)
        elements = legacy_element_values(element_result.values, text=parsed.text)
        evidence_payload = element_evidence_payload(element_result, parsed=parsed)
        requires_review, review_reason = merge_element_review(parsed, element_result)
        suggestion = classify_contract_type(
            filename=claim.filename, text=parsed.text,
            available_types=available, profiles=profiles,
        )
        status = target_status(
            suggestion.suggested_type, suggestion.confidence,
            auto_ready_eligible=suggestion.auto_ready_eligible,
            requires_review=requires_review,
        )
        with SessionLocal() as db:
            item = _publication_item(db, claim)
            if item is None:
                return {"item_id": item_id, "status": "unchanged"}
            apply_parse_quality(item.contract, parsed)
            # 在合同锁内合并最新的人工日期确认，保留同一原文件的确认信息。
            merge_confirmed_sign_date(elements, item.contract.elements_json, item.contract.content_sha256)
            item.contract.requires_review = requires_review
            item.contract.review_reason = review_reason
            item.contract.elements_json = json.dumps(elements, ensure_ascii=False)
            item.contract.element_evidence_json = json.dumps(
                evidence_payload,
                ensure_ascii=False,
            )
            item.contract.suggested_type = suggestion.suggested_type
            item.contract.type_confidence = suggestion.confidence
            item.contract.type_evidence_json = json.dumps(suggestion.evidence, ensure_ascii=False)
            if item.contract.type_confirmed_at is None:
                item.contract.contract_type = (
                    suggestion.suggested_type
                    if suggestion.confidence >= settings.CONTRACT_TYPE_CONFIRM_THRESHOLD
                    else ""
                )
            item.contract.status = "review_required" if requires_review else "parsed"
            item.status = status
            item.error_code = None
            item.error_message = None
            if item.contract.content_sha256:
                save_parse_cache(db, item.contract, parsed)
            refresh_import_batch(item.batch)
            db.commit()
            return {"item_id": item_id, "status": status}
    except Exception as exc:
        failure = parse_failure(exc)
        # 成功发布若中途出错，前一会话先回滚；失败也必须重新验证领取身份。
        with SessionLocal() as db:
            item = _publication_item(db, claim)
            if item is None:
                return {"item_id": item_id, "status": "unchanged"}
            item.status = "failed"
            item.error_code = failure.code
            item.error_message = failure.message
            if item.contract is not None:
                item.contract.status = "failed"
                item.contract.requires_review = False
                item.contract.ocr_confidence = None
                item.contract.review_reason = failure.message[:255]
                item.contract.elements_json = json.dumps(merge_confirmed_sign_date(
                    {}, item.contract.elements_json, item.contract.content_sha256,
                ), ensure_ascii=False)
                item.contract.element_evidence_json = "{}"
            log.error(
                "import.parse_failed",
                item_id=item.id,
                contract_id=item.contract_id,
                code=failure.code,
                exception_type=type(exc).__name__,
                attempts=item.attempts,
            )
            refresh_import_batch(item.batch)
            db.commit()
            return {"item_id": item_id, "status": "failed"}
