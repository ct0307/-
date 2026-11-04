"""授权范围内的人工终审；终审指纹绑定风险意见及机器任务快照。"""
from datetime import datetime, timezone
import json
from fastapi import HTTPException
from sqlalchemy import func
from app.api.deps import require_department_access
from app.models.models import AuditWorkflow, AuditBatchItem, AuditLog, Contract, Risk, Rectification
from app.services import audit_log
from app.services.audit.workflow import fingerprint, group_risks
from app.services.rag.applicability import resolve_legal_as_of
from app.services.rag.revision import current_knowledge_revision, lock_knowledge_revision, revision_matches
from app.services.sign_date import read_elements


def save_workflow(db, contract, job_id, workflow, checks):
    row = db.query(AuditWorkflow).filter_by(contract_id=contract.id, audit_generation=contract.audit_generation).first()
    if row is None:
        row = AuditWorkflow(contract_id=contract.id,audit_generation=contract.audit_generation,version=0)
        db.add(row)
    else:
        row.version += 1
    row.audit_job_id = job_id
    row.snapshot_json = json.dumps({**workflow, 'cross_checks': checks}, ensure_ascii=False)
    row.published_fingerprint = ''
    row.review_json = '{}'
    row.reviewed_by = None
    row.reviewed_at = None
    db.flush()
    return row


def _load(db, contract_id, user, *, lock=False):
    query = db.query(Contract).filter(Contract.id==contract_id,Contract.deleted_at.is_(None))
    if lock:
        query = query.with_for_update(of=Contract).populate_existing()
    contract = query.first()
    if contract is None: raise HTTPException(404, '合同不存在或已删除')
    require_department_access(user, contract.department)
    if user.role not in {'legal','finance','admin'}: raise HTTPException(403,'仅审查人员可查看终审证据')
    row = db.query(AuditWorkflow).filter_by(contract_id=contract_id,audit_generation=contract.audit_generation).first()
    jobs = db.query(AuditBatchItem).filter_by(contract_id=contract_id).order_by(AuditBatchItem.id.desc())
    if lock:
        jobs = jobs.with_for_update(of=AuditBatchItem).populate_existing()
    job = jobs.first()
    risks = [] if row is None else db.query(Risk).filter(Risk.contract_id==contract_id,Risk.audit_job_id==row.audit_job_id).order_by(Risk.id).all()
    return contract,row,job,risks


def _view(contract,row,job,risks,user,db):
    if row is None:
        return dict(state='not_available',can_finalize=False,groups=[],conflicts=[],directed_reviews=[],
                    message='当前代次尚无工作流快照；历史记录需重新审查后使用终审。')
    snapshot = json.loads(row.snapshot_json)
    records = [{field:getattr(r,field) for field in ('id','claim_id','agent','category','original_text','level',
                'risk_reason','suggestion','review_status','evidence_status','basis','support_validator_version',
                'support_relation_status','original_text_verified','requires_manual_review','rag_sources')}
               for r in risks]
    modification_ids = [risk.id for risk in risks if risk.review_status == 'to_modify']
    links = db.query(Rectification.risk_id, Rectification.id).filter(
        Rectification.risk_id.in_(modification_ids),
    ).order_by(Rectification.risk_id, Rectification.id).all() if modification_ids else []
    linked_ids = {risk_id for risk_id, _ in links}
    missing_rectifications = [dict(risk_id=risk.id, category=risk.category) for risk in risks
                              if risk.id in modification_ids and risk.id not in linked_ids]
    # 状态不变但人工意见更新也必须使旧发布失效；审计日志与风险复核同事务落库。
    review_revision = db.query(func.max(AuditLog.id)).filter(
        AuditLog.action == 'update_risk',
        AuditLog.target.in_([f'risk:{risk.id}' for risk in risks]),
    ).scalar() if risks else None
    current = fingerprint(dict(snapshot=snapshot,risks=records,generation=contract.audit_generation,
                               review_revision=review_revision,
                               rectification_links=[list(link) for link in links],
                               elements=contract.elements_json,requires_review=contract.requires_review,
                               review_reason=contract.review_reason,parse_source=contract.parse_source,
                               ocr_confidence=contract.ocr_confidence,contract_type=contract.contract_type,
                               content_hash=contract.content_sha256,department=contract.department,
                               latest_job=job.id if job else None,job_result=job.result_json if job else None))
    identity = snapshot.get('identity') or {}
    legal_context = resolve_legal_as_of(read_elements(contract.elements_json))
    current_revision = current_knowledge_revision(db)
    revision_stale = (
        not revision_matches(identity.get('knowledge_revision'), current_revision)
        or snapshot.get('knowledge_stale') is True
    )
    legal_context_stale = (
        'legal_as_of' not in identity
        or identity.get('legal_as_of') != (legal_context.as_of.isoformat() if legal_context.as_of else None)
        or identity.get('legal_as_of_source') != legal_context.source
    )
    knowledge_stale = revision_stale or legal_context_stale
    stale_reasons = []
    if revision_stale:
        stale_reasons.append(dict(code='KNOWLEDGE_CHANGED', message='法规知识库已更新，当前结果基于旧版或未记录版本的资料。'))
    if legal_context_stale:
        stale_reasons.append(dict(code='LEGAL_CONTEXT_CHANGED', message='签订日期或法规适用时点已变化，当前结果未按现时点核验。'))
    job_stale = (job is None and row.audit_job_id is not None) or job is not None and (
        job.id != row.audit_job_id or job.status not in {'done','review_required'}
        or job.audit_generation != contract.audit_generation
    )
    if job is None and row.audit_job_id is not None:
        stale_reasons.append(dict(code='AUDIT_JOB_MISSING', message='当前结果对应的审查任务已不可用，无法核对完整执行记录。'))
    if job is not None:
        if job.id != row.audit_job_id:
            stale_reasons.append(dict(code='AUDIT_JOB_CHANGED', message='已有更新的审查任务，当前工作流并非最新任务的结果。'))
        if job.audit_generation != contract.audit_generation:
            stale_reasons.append(dict(code='AUDIT_GENERATION_CHANGED', message='合同审查代次已变化，当前任务不属于本次审查。'))
        if job.status not in {'done', 'review_required'}:
            running = job.status in {'queued', 'parsing', 'reviewing', 'validating'}
            stale_reasons.append(dict(code='AUDIT_IN_PROGRESS' if running else 'AUDIT_JOB_INCOMPLETE',
                                      message='最新审查任务仍在处理中，请等待完成后刷新工作流。' if running else '最新审查任务未成功完成，尚无可终审的完整结果。'))
    if job is not None and row.audit_job_id == job.id:
        try:
            job_result = json.loads(job.result_json)
        except (ValueError, TypeError):
            job_result = {}
        fence = snapshot.get('execution_fence') or {}
        execution_stale = (
            not fence.get('execution_token')
            or fence.get('execution_token') != job_result.get('execution_token')
            or fence.get('audit_job_id') != job.id
            or fence.get('audit_generation') != job.audit_generation
            or job.execution_token is not None
        )
        job_stale = job_stale or execution_stale
        if execution_stale:
            stale_reasons.append(dict(code='AUDIT_EXECUTION_CHANGED', message='任务执行记录与当前结果快照不一致，不能沿用该结果终审。'))
    # 历史会审登记曾写入 three_review；仅兼容此展示状态，其他有效性校验照常执行。
    contract_stale = contract.status not in {'done', 'review_required', 'three_review'}
    if contract_stale:
        stale_reasons.append(dict(code='CONTRACT_NOT_READY', message='合同当前尚未形成完整审查结果，不能进行终审。'))
    stale = knowledge_stale or job_stale or contract_stale
    state = 'stale' if stale else 'published' if row.published_fingerprint == current else 'review_changed' if row.published_fingerprint else 'awaiting_review'
    directed = snapshot.get('directed_reviews', [])
    conflicts = {str(c['id']): dict(id=str(c['id']),trigger=c.get('trigger','需人工确认'),
                                   note=c.get('note','')) for c in snapshot.get('cross_checks',[]) if c.get('verdict')=='conflict'}
    for item in directed:
        if item['status'] != 'reviewed' or item['verdict'] != 'agree':
            key=item['check_id']
            trigger = ('复查意见存在分歧' if item.get('status') == 'reviewed' and item.get('verdict') == 'disagree'
                       else '复查缺少输入' if item.get('reason_code') == 'MISSING_REVIEW_INPUT'
                       else '复查未形成明确意见' if item.get('reason_code') == 'FACT_REVIEW_ONLY'
                       else '自动复查未完成')
            conflicts.setdefault(key,dict(id=key,trigger=trigger,note=item.get('reason_code','')))
    running_job = job is not None and job.status in {'queued', 'parsing', 'reviewing', 'validating'}
    return dict(state=state,version=row.version,generation=row.audit_generation,audit_job_id=row.audit_job_id,
                review_fingerprint=current,can_finalize=user.role in {'legal','admin'} and not stale,
                knowledge_stale=knowledge_stale,current_knowledge_revision=current_revision,
                stale_reasons=stale_reasons,recovery_action='wait' if running_job else 'reaudit' if stale else None,
                recovery_batch_id=job.batch_id if running_job else None,
                groups=group_risks(records),pending_count=sum(r.review_status=='pending' for r in risks),
                missing_rectifications=missing_rectifications,
                requires_quality_ack=bool(contract.requires_review),conflicts=list(conflicts.values()),
                directed_reviews=directed,identity=snapshot.get('identity',{}),budget=snapshot.get('budget',{}),
                reviewed_by=row.reviewed_by,reviewed_at=row.reviewed_at,review=json.loads(row.review_json))


def workflow_view(db,contract_id,user):
    return _view(*_load(db,contract_id,user),user,db)


def finalize_workflow(db,contract_id,user,values):
    if user.role not in {'legal','admin'}: raise HTTPException(403,'仅法务或管理员可终审发布')
    contract,row,job,risks = _load(db,contract_id,user)
    view = _view(contract,row,job,risks,user,db)
    if row is None or not view['can_finalize']: raise HTTPException(409,'当前审查尚不可终审')
    # 预览只用于提前报错；实际决定在新短事务持锁后重读。
    db.rollback()
    try:
        lock_knowledge_revision(db, write=True)
        return _finalize_locked(db, contract_id, user, values)
    except BaseException:
        db.rollback()
        raise


def _finalize_locked(db, contract_id, user, values):
    # 固定锁顺序：知识修订 → 合同 → 最新任务；提交终审前始终保留这些锁。
    db.expire_all()
    contract,row,job,risks = _load(db,contract_id,user,lock=True)
    view = _view(contract,row,job,risks,user,db)
    if row is None or not view['can_finalize']:
        db.rollback()
        raise HTTPException(409, '当前审查尚不可终审')
    if (values.get('expected_generation') != row.audit_generation or values.get('expected_version') != row.version
            or values.get('review_fingerprint') != view['review_fingerprint']):
        raise HTTPException(409,'审查或人工意见已变化，请刷新后重新确认')
    if view['pending_count']: raise HTTPException(409,'请先逐项复核所有风险')
    if view['missing_rectifications']: raise HTTPException(409,'需修改风险必须先关联整改任务')
    if not str(values.get('comment','')).strip(): raise HTTPException(422,'必须填写终审意见')
    if view['requires_quality_ack'] and not str(values.get('quality_comment','')).strip():
        raise HTTPException(422,'必须记录解析和审查质量问题的人工核验情况')
    resolutions=values.get('conflict_resolutions',{})
    required={c['id'] for c in view['conflicts']}
    if set(resolutions) != required or any(not str(v).strip() for v in resolutions.values()):
        raise HTTPException(422,'必须逐项填写当前冲突的裁决意见')
    # CAS 阻止重复终审覆盖；指纹使风险意见或代次的并发变化立即令终审失效。
    changed=db.query(AuditWorkflow).filter_by(id=row.id,version=values['expected_version']).update({
        'version':row.version+1,'published_fingerprint':view['review_fingerprint'],
        'review_json':json.dumps(values,ensure_ascii=False),'reviewed_by':user.id,
        'reviewed_at':datetime.now(timezone.utc)},synchronize_session=False)
    if not changed:
        db.rollback()
        raise HTTPException(409,'终审已被其他人更新，请刷新')
    audit_log.record(db,user_id=user.id,action='finalize_audit',target=f'contract:{contract_id}',
                     detail=json.dumps(dict(generation=row.audit_generation,**values),ensure_ascii=False))
    db.commit(); db.expire_all()
    return workflow_view(db,contract_id,user)
