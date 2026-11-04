"""可恢复合同导入收件箱端点。"""

import hashlib
import json
import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Response, UploadFile, status
from sqlalchemy import exists
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_department_access
from app.core.config import settings
from app.core.crypto import encrypt_bytes
from app.db.session import get_db
from app.models.models import (
    AuditBatchItem,
    AuditLog,
    Contract,
    ImportAppendRequest,
    ImportBatch,
    ImportBatchItem,
    User,
)
from app.schemas.import_batch import ConfirmImportItem, ImportBatchOut, ImportItemOut
from app.services.batch.service import ACTIVE_AUDIT_ITEM_STATUSES
from app.services.imports.file_validation import FileValidationError, validate_upload
from app.services.imports.capacity import (
    capacity_error as _capacity_error,
    existing_batch_bytes,
    record_upload_sizes,
    serialize_append_transaction,
)
from app.services.imports.errors import DISPATCH_PENDING, failure_for_code
from app.services.imports.service import summarize_import
from app.tasks.dispatcher import dispatch_import_item

router = APIRouter()

_ALLOWED_EXTENSIONS = frozenset({".pdf", ".docx", ".txt"})
@dataclass(frozen=True)
class PreparedUpload:
    source: UploadFile
    filename: str
    extension: str
    size: int
    content_sha256: str


def _prepare_uploads(files: list[UploadFile]) -> list[PreparedUpload]:
    prepared: list[PreparedUpload] = []
    for file in files:
        filename = os.path.basename(file.filename or "unknown")
        digest = hashlib.sha256()
        size = 0
        while chunk := file.file.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
        file.file.seek(0)
        prepared.append(PreparedUpload(
            source=file,
            filename=filename,
            extension=os.path.splitext(filename)[1].lower(),
            size=size,
            content_sha256=digest.hexdigest(),
        ))
    return prepared


def _request_fingerprint(department: str, uploads: list[PreparedUpload]) -> str:
    payload = {
        "department": department,
        "files": [
            {
                "filename": upload.filename,
                "size": upload.size,
                "content_sha256": upload.content_sha256,
            }
            for upload in uploads
        ],
    }
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _raise_idempotency_conflict() -> None:
    raise HTTPException(
        status.HTTP_409_CONFLICT,
        {"code": "IDEMPOTENCY_CONFLICT", "message": "幂等键已用于其他合同上传请求"},
    )


def _append_prepared_uploads(
    batch: ImportBatch,
    uploads: list[PreparedUpload],
    *,
    department: str,
    operation_key: str,
    created_paths: list[str],
) -> list[ImportBatchItem]:
    new_items: list[ImportBatchItem] = []
    filenames = {
        item.filename
        for item in batch.items
        if item.status != "deleted"
    }
    for index, upload in enumerate(uploads):
        content = upload.source.file.read() if upload.size <= settings.max_file_size_bytes else b""
        error_code = None
        error_message = None
        if upload.filename in filenames:
            error_code, error_message = "DUPLICATE_FILENAME", "本批次存在同名文件"
        elif upload.extension not in _ALLOWED_EXTENSIONS:
            error_code, error_message = "UNSUPPORTED_FILE_TYPE", "不支持的文件类型"
        elif upload.size > settings.max_file_size_bytes:
            error_code, error_message = "FILE_TOO_LARGE", "文件超过大小限制"
        elif not content:
            error_code, error_message = "EMPTY_FILE", "文件为空"
        else:
            try:
                validate_upload(upload.filename, content)
            except FileValidationError as exc:
                error_code, error_message = exc.code, exc.message
        filenames.add(upload.filename)

        if error_code:
            item = ImportBatchItem(
                filename=upload.filename,
                status="failed",
                error_code=error_code,
                error_message=error_message,
            )
        else:
            stored_path = os.path.join(
                settings.storage_path,
                f"{uuid.uuid4().hex}{upload.extension}",
            )
            with open(stored_path, "wb") as stream:
                stream.write(encrypt_bytes(content))
            created_paths.append(stored_path)
            contract = Contract(
                filename=upload.filename,
                storage_path=stored_path,
                contract_type="",
                department=department,
                status="uploaded",
                uploaded_by=batch.owner_id,
                upload_idempotency_key=hashlib.sha256(
                    f"{operation_key}:{index}".encode()
                ).hexdigest(),
                content_sha256=upload.content_sha256,
            )
            item = ImportBatchItem(filename=upload.filename, contract=contract, status="queued")
        batch.items.append(item)
        new_items.append(item)
    return new_items


def _dispatch_import_item(item_id: int) -> str:
    return dispatch_import_item(item_id)


def _dispatch_with_recovery(db: Session, item: ImportBatchItem) -> None:
    """提交后的派发失败转为可重试；已被执行者领取的状态不回退。"""
    item_id, attempts = item.id, item.attempts
    try:
        _dispatch_import_item(item_id)
    except Exception:
        db.rollback()
        db.query(ImportBatchItem).filter(
            ImportBatchItem.id == item_id,
            ImportBatchItem.status == "queued",
            ImportBatchItem.attempts == attempts,
        ).update({
            ImportBatchItem.status: "failed",
            ImportBatchItem.error_code: DISPATCH_PENDING.code,
            ImportBatchItem.error_message: DISPATCH_PENDING.message,
        }, synchronize_session=False)
        db.commit()
        db.expire_all()


def _lock_import_draft(db: Session, contract: Contract) -> Contract:
    """与审查领取共用合同互斥点，仅允许修改尚未进入审查的草稿。"""
    active_job = exists().where(
        AuditBatchItem.contract_id == Contract.id,
        AuditBatchItem.status.in_(ACTIVE_AUDIT_ITEM_STATUSES),
    )
    claimed = db.query(Contract).filter(
        Contract.id == contract.id,
        Contract.department == contract.department,
        Contract.deleted_at.is_(None),
        Contract.audit_generation == 0,
        Contract.status.notin_((*ACTIVE_AUDIT_ITEM_STATUSES, "done")),
        ~active_job,
    ).update({Contract.audit_generation: Contract.audit_generation}, synchronize_session=False)
    if claimed != 1:
        raise HTTPException(status.HTTP_409_CONFLICT, "合同已进入审查、归属已变化或已删除，不能修改导入草稿")
    db.refresh(contract)
    return contract


def _visible_import_status(item: ImportBatchItem) -> str:
    """旧派发失败记录也显示失败与重试入口，不把它伪装成正在排队。"""
    if item.status == "queued" and item.error_code == DISPATCH_PENDING.code:
        return "failed"
    return item.status


def _item_out(item: ImportBatchItem) -> ImportItemOut:
    contract = item.contract
    failure = failure_for_code(item.error_code)
    return ImportItemOut(
        id=item.id,
        contract_id=item.contract_id,
        filename=item.filename,
        status=_visible_import_status(item),
        error_code=item.error_code,
        error_message=item.error_message,
        error_action=failure.action if failure else None,
        retryable=failure.retryable if failure else False,
        correlation_id=f"import-item:{item.id}" if item.error_code else None,
        suggested_type=contract.suggested_type if contract else "",
        confidence=contract.type_confidence if contract else None,
        confirmed_type=contract.contract_type if contract else "",
        department=contract.department if contract else "",
        requires_review=contract.requires_review if contract else False,
        ocr_confidence=contract.ocr_confidence if contract else None,
    )


def _refresh_batch(batch: ImportBatch) -> None:
    summary = summarize_import([_visible_import_status(item) for item in batch.items])
    batch.total = summary.total
    batch.ready = summary.ready
    batch.failed = summary.failed
    batch.status = summary.status


def _batch_out(batch: ImportBatch) -> ImportBatchOut:
    _refresh_batch(batch)
    return ImportBatchOut(
        id=batch.id,
        status=batch.status,
        total=batch.total,
        ready=batch.ready,
        failed=batch.failed,
        created_at=batch.created_at,
        updated_at=batch.updated_at,
        items=[_item_out(item) for item in batch.items if item.status != "deleted"],
    )


def _get_batch(
    db: Session,
    batch_id: int,
    user: User,
    *,
    lock: bool = False,
) -> ImportBatch:
    query = db.query(ImportBatch).filter(ImportBatch.id == batch_id)
    if lock:
        query = query.with_for_update()
    batch = query.first()
    if not batch:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "导入批次不存在")
    if user.role == "admin":
        return batch
    departments = {
        item.contract.department
        for item in batch.items
        if item.contract is not None and item.status != "deleted"
    }
    if not departments:
        if batch.owner_id == user.id:
            return batch
        raise HTTPException(status.HTTP_403_FORBIDDEN, "无权访问该导入批次")
    for department in departments:
        require_department_access(user, department)
    return batch


def _get_item(db: Session, batch_id: int, item_id: int, user: User) -> tuple[ImportBatch, ImportBatchItem]:
    batch = _get_batch(db, batch_id, user)
    item = next((candidate for candidate in batch.items if candidate.id == item_id), None)
    if not item:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "导入项不存在")
    if item.contract:
        require_department_access(user, item.contract.department)
    return batch, item


@router.get("/limits")
def get_import_limits(user: User = Depends(get_current_user)) -> dict[str, int]:
    """认证后读取与所有上传接口一致的当前容量配置（MB 按 1024² 字节计）。"""
    return {
        "max_file_mb": settings.MAX_UPLOAD_MB,
        "max_batch_files": settings.MAX_BATCH_FILES,
        "max_batch_mb": settings.MAX_BATCH_MB,
    }


@router.post("", response_model=ImportBatchOut, status_code=status.HTTP_202_ACCEPTED)
def create_import(
    files: list[UploadFile] = File(...),
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    department: str = Form(""),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ImportBatchOut:
    key = idempotency_key.strip()
    if not 8 <= len(key) <= 128:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Idempotency-Key 长度必须为 8 至 128")
    if not files:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "至少上传 1 份合同")
    target_department = (department or user.department).strip()
    require_department_access(user, target_department)
    uploads = _prepare_uploads(files)
    request_fingerprint = _request_fingerprint(target_department, uploads)
    existing = db.query(ImportBatch).filter(
        ImportBatch.owner_id == user.id,
        ImportBatch.idempotency_key == key,
    ).first()
    if existing:
        if existing.request_fingerprint and existing.request_fingerprint != request_fingerprint:
            _raise_idempotency_conflict()
        return _batch_out(existing)

    if len(files) > settings.MAX_BATCH_FILES:
        raise _capacity_error("BATCH_TOO_LARGE", f"单批最多上传 {settings.MAX_BATCH_FILES} 份合同")
    if sum(upload.size for upload in uploads) > settings.max_batch_size_bytes:
        raise _capacity_error("BATCH_TOO_LARGE", f"单批总大小不得超过 {settings.MAX_BATCH_MB}MB")

    batch = ImportBatch(
        owner_id=user.id,
        idempotency_key=key,
        request_fingerprint=request_fingerprint,
        department=target_department,
        total=len(uploads),
    )
    os.makedirs(settings.storage_path, exist_ok=True)
    created_paths: list[str] = []
    try:
        db.add(batch)
        db.flush()
        new_items = _append_prepared_uploads(
            batch,
            uploads,
            department=target_department,
            operation_key=key,
            created_paths=created_paths,
        )
        record_upload_sizes(db, new_items, [upload.size for upload in uploads], user_id=user.id)
        db.add(AuditLog(
            user_id=user.id,
            action="import_create",
            target=f"import:{batch.id}",
            detail=f"files={len(files)},department={target_department}",
        ))
        _refresh_batch(batch)
        db.commit()
        db.refresh(batch)
    except IntegrityError as exc:
        db.rollback()
        for path in created_paths:
            if os.path.isfile(path):
                os.unlink(path)
        duplicate = db.query(ImportBatch).filter(
            ImportBatch.owner_id == user.id,
            ImportBatch.idempotency_key == key,
        ).first()
        if duplicate:
            if duplicate.request_fingerprint != request_fingerprint:
                _raise_idempotency_conflict()
            return _batch_out(duplicate)
        raise HTTPException(status.HTTP_409_CONFLICT, "导入请求冲突") from exc
    except Exception:
        db.rollback()
        for path in created_paths:
            if os.path.isfile(path):
                os.unlink(path)
        raise

    for item in new_items:
        if item.status != "queued":
            continue
        _dispatch_with_recovery(db, item)
    _refresh_batch(batch)
    db.commit()
    return _batch_out(batch)


@router.post("/{batch_id}/items", response_model=ImportBatchOut, status_code=status.HTTP_202_ACCEPTED)
def append_import_items(
    batch_id: int,
    files: list[UploadFile] = File(...),
    idempotency_key: str = Header(..., alias="Idempotency-Key"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ImportBatchOut:
    with serialize_append_transaction(db):
        return _append_import_items(batch_id, files, idempotency_key, db, user)


def _append_import_items(
    batch_id: int,
    files: list[UploadFile],
    idempotency_key: str,
    db: Session,
    user: User,
) -> ImportBatchOut:
    key = idempotency_key.strip()
    if not 8 <= len(key) <= 128:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Idempotency-Key 长度必须为 8 至 128")
    if not files:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "至少上传 1 份合同")

    batch = _get_batch(db, batch_id, user)
    if batch.owner_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只有收件箱所有者可以继续添加合同")
    target_department = batch.department.strip()
    if not target_department:
        departments = {
            item.contract.department
            for item in batch.items
            if item.contract is not None and item.status != "deleted"
        }
        if len(departments) > 1:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                {
                    "code": "IMPORT_BATCH_DEPARTMENT_UNDETERMINED",
                    "message": "旧收件箱包含多个归属部门，无法继续追加合同",
                },
            )
        target_department = next(iter(departments), user.department).strip()
        batch.department = target_department
    require_department_access(user, target_department)
    uploads = _prepare_uploads(files)
    request_fingerprint = _request_fingerprint(target_department, uploads)
    batch = _get_batch(db, batch_id, user, lock=True)
    db.expire(batch, ["items"])
    existing_request = db.query(ImportAppendRequest).filter(
        ImportAppendRequest.batch_id == batch.id,
        ImportAppendRequest.idempotency_key == key,
    ).first()
    if existing_request:
        if existing_request.request_fingerprint != request_fingerprint:
            _raise_idempotency_conflict()
        return _batch_out(batch)
    visible_count = sum(item.status != "deleted" for item in batch.items)
    if visible_count + len(uploads) > settings.MAX_BATCH_FILES:
        raise _capacity_error("BATCH_TOO_LARGE", f"单个收件箱最多包含 {settings.MAX_BATCH_FILES} 份合同")
    if sum(upload.size for upload in uploads) + existing_batch_bytes(db, batch) > settings.max_batch_size_bytes:
        raise _capacity_error("BATCH_TOO_LARGE", f"追加后单批总大小不得超过 {settings.MAX_BATCH_MB}MB")

    os.makedirs(settings.storage_path, exist_ok=True)
    created_paths: list[str] = []
    try:
        db.add(ImportAppendRequest(
            batch_id=batch.id,
            idempotency_key=key,
            request_fingerprint=request_fingerprint,
        ))
        new_items = _append_prepared_uploads(
            batch,
            uploads,
            department=target_department,
            operation_key=key,
            created_paths=created_paths,
        )
        record_upload_sizes(db, new_items, [upload.size for upload in uploads], user_id=user.id)

        db.add(AuditLog(
            user_id=user.id,
            action="import_append",
            target=f"import:{batch.id}",
            detail=f"files={len(uploads)},department={target_department}",
        ))
        _refresh_batch(batch)
        db.commit()
        db.refresh(batch)
    except IntegrityError as exc:
        db.rollback()
        for path in created_paths:
            if os.path.isfile(path):
                os.unlink(path)
        duplicate = db.query(ImportAppendRequest).filter(
            ImportAppendRequest.batch_id == batch_id,
            ImportAppendRequest.idempotency_key == key,
        ).first()
        if duplicate:
            if duplicate.request_fingerprint != request_fingerprint:
                _raise_idempotency_conflict()
            replay_batch = _get_batch(db, batch_id, user)
            return _batch_out(replay_batch)
        raise HTTPException(status.HTTP_409_CONFLICT, "追加请求冲突") from exc
    except Exception:
        db.rollback()
        for path in created_paths:
            if os.path.isfile(path):
                os.unlink(path)
        raise

    for item in new_items:
        if item.status != "queued":
            continue
        _dispatch_with_recovery(db, item)
    _refresh_batch(batch)
    db.commit()
    return _batch_out(batch)


@router.get("/{batch_id}", response_model=ImportBatchOut)
def get_import(
    batch_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ImportBatchOut:
    batch = _get_batch(db, batch_id, user)
    return _batch_out(batch)


@router.patch("/{batch_id}/items/{item_id}", response_model=ImportItemOut)
def confirm_item(
    batch_id: int,
    item_id: int,
    body: ConfirmImportItem,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ImportItemOut:
    with serialize_append_transaction(db):
        batch, item = _get_item(db, batch_id, item_id, user)
        if not item.contract:
            raise HTTPException(status.HTTP_409_CONFLICT, "当前导入项不能确认")
        contract = _lock_import_draft(db, item.contract)
        db.refresh(item)
        if item.status not in {"awaiting_confirmation", "ready"}:
            raise HTTPException(status.HTTP_409_CONFLICT, "当前导入项不能确认")
        require_department_access(user, body.department)
        before = {"type": contract.contract_type, "department": contract.department}
        contract.contract_type = body.contract_type.strip()
        contract.department = body.department.strip()
        contract.type_confirmed_by = user.id
        contract.type_confirmed_at = datetime.now(timezone.utc)
        item.status = "ready"
        db.add(AuditLog(
            user_id=user.id,
            action="contract_type_confirm",
            target=f"contract:{contract.id}",
            detail=f"before={before},type={contract.contract_type},department={contract.department}",
        ))
        _refresh_batch(batch)
        db.commit()
        db.refresh(item)
        return _item_out(item)


@router.post("/{batch_id}/items/{item_id}/retry", response_model=ImportItemOut)
def retry_item(
    batch_id: int,
    item_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ImportItemOut:
    with serialize_append_transaction(db):
        batch, item = _get_item(db, batch_id, item_id, user)
        if item.contract is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "仅解析失败或派发失败的合同可以重试")
        _lock_import_draft(db, item.contract)
        db.refresh(item)
        legacy_dispatch_failure = item.status == "queued" and item.error_code == DISPATCH_PENDING.code
        if item.status != "failed" and not legacy_dispatch_failure:
            raise HTTPException(status.HTTP_409_CONFLICT, "仅解析失败或派发失败的合同可以重试")
        item.status = "queued"
        item.error_code = None
        item.error_message = None
        _refresh_batch(batch)
        db.commit()
        _dispatch_with_recovery(db, item)
        _refresh_batch(batch)
        db.commit()
        db.refresh(item)
        return _item_out(item)


@router.delete("/{batch_id}/items/{item_id}/record", status_code=status.HTTP_204_NO_CONTENT)
def remove_failed_record(
    batch_id: int,
    item_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    batch, item = _get_item(db, batch_id, item_id, user)
    if item.status != "failed" or item.contract_id is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "该记录已生成合同，不能直接移出")
    db.delete(item)
    db.flush()
    _refresh_batch(batch)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{batch_id}/items/{item_id}/draft", response_model=ImportItemOut)
def delete_contract_draft(
    batch_id: int,
    item_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ImportItemOut:
    batch, item = _get_item(db, batch_id, item_id, user)
    contract = item.contract
    protected_contract_statuses = ACTIVE_AUDIT_ITEM_STATUSES | {"done", "review_required"}
    if (
        not contract
        or item.status in {"auditing", "done"}
        or contract.status in protected_contract_statuses
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"code": "CONTRACT_BUSY", "message": "审查中或已审查合同不能删除"},
        )
    deleted_at = datetime.now(timezone.utc)
    active_audit = exists().where(
        AuditBatchItem.contract_id == Contract.id,
        AuditBatchItem.status.in_(ACTIVE_AUDIT_ITEM_STATUSES),
    )
    deleted = db.query(Contract).filter(
        Contract.id == contract.id,
        Contract.deleted_at.is_(None),
        Contract.status.notin_(protected_contract_statuses),
        ~active_audit,
    ).update(
        {Contract.deleted_at: deleted_at, Contract.deleted_by: user.id},
        synchronize_session=False,
    )
    if deleted != 1:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {"code": "CONTRACT_BUSY", "message": "审查中或已审查合同不能删除"},
        )
    db.expire(contract)
    item.status = "deleted"
    db.add(AuditLog(
        user_id=user.id,
        action="contract_draft_delete",
        target=f"contract:{contract.id}",
        detail=f"retention_days={settings.CONTRACT_TRASH_RETENTION_DAYS}",
    ))
    _refresh_batch(batch)
    db.commit()
    db.refresh(item)
    return _item_out(item)


@router.post("/{batch_id}/items/{item_id}/restore", response_model=ImportItemOut)
def restore_contract_draft(
    batch_id: int,
    item_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ImportItemOut:
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "仅管理员可以恢复合同草稿")
    batch, item = _get_item(db, batch_id, item_id, user)
    contract = item.contract
    if not contract or item.status != "deleted" or contract.deleted_at is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "合同草稿不在回收站")
    deleted_at = contract.deleted_at
    if deleted_at.tzinfo is None:
        deleted_at = deleted_at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - deleted_at > timedelta(days=settings.CONTRACT_TRASH_RETENTION_DAYS):
        raise HTTPException(status.HTTP_410_GONE, "合同草稿已超过恢复期限")
    contract.deleted_at = None
    contract.deleted_by = None
    item.status = (
        "ready"
        if contract.contract_type and contract.type_confirmed_by and contract.type_confirmed_at
        else "awaiting_confirmation"
    )
    db.add(AuditLog(user_id=user.id, action="contract_draft_restore", target=f"contract:{contract.id}"))
    _refresh_batch(batch)
    db.commit()
    db.refresh(item)
    return _item_out(item)
