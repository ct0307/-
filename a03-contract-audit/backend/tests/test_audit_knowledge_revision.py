"""使用合成合同和临时 SQLite 验证审查知识版本边界。"""
from datetime import date
import json
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db.session import Base
from app.models.models import AuditBatch, AuditBatchItem, AuditWorkflow, Contract, KnowledgeIndexState, Risk, User
from app.services.audit import auditor, finalization, runner
from app.services.audit.workflow import runtime_identity
from app.services.parser.extractor import DocumentParseResult
from app.services.rag import revision
from app.services.rag.snapshot import RetrievalSnapshot


@pytest.fixture
def data(tmp_path):
    engine = create_engine(f'sqlite:///{(tmp_path / "knowledge-audit.db").as_posix()}')
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(username='revision-legal', password_hash='x', role='legal', department='法务')
        db.add_all([user, KnowledgeIndexState(id=1, revision=7)])
        db.flush()
        contract = Contract(filename='合成.txt', storage_path='unused', department='法务',
                            uploaded_by=user.id, status='done', audit_generation=1,
                            elements_json=json.dumps({'sign_date': '2026-11-01', 'sign_date_confirmed': True}))
        db.add(contract)
        db.commit()
        yield db, user, contract
    engine.dispose()


def _identity():
    return {'knowledge_revision': 7, 'legal_as_of': '2026-11-01',
            'legal_as_of_source': 'confirmed_sign_date'}


def _workflow(db, contract, identity=None):
    finalization.save_workflow(db, contract, None,
                               {'identity': _identity() if identity is None else identity}, [])
    db.commit()


def _values(view):
    return dict(expected_generation=view['generation'], expected_version=view['version'],
                review_fingerprint=view['review_fingerprint'], comment='合成数据人工终审',
                quality_comment='已核对', conflict_resolutions={})


def test_identity_binds_legal_date_and_source():
    first = runtime_identity('合成合同', knowledge_revision=7, legal_as_of=date(2026, 11, 1),
                             legal_as_of_source='confirmed_sign_date')
    second = runtime_identity('合成合同', knowledge_revision=7, legal_as_of=date(2026, 11, 2),
                              legal_as_of_source='confirmed_sign_date')
    assert first['legal_as_of'] == '2026-11-01'
    assert first['legal_as_of_source'] == 'confirmed_sign_date'
    assert first['fingerprint'] != second['fingerprint']


@pytest.mark.parametrize('identity', [{}, {'knowledge_revision': 7}, {**_identity(), 'knowledge_revision': 6}])
def test_old_or_changed_knowledge_snapshot_cannot_finalize(data, identity):
    db, user, contract = data
    _workflow(db, contract, identity)
    view = finalization.workflow_view(db, contract.id, user)
    assert view['state'] == 'stale'
    assert view['can_finalize'] is False
    with pytest.raises(HTTPException) as caught:
        finalization.finalize_workflow(db, contract.id, user, _values(view))
    assert caught.value.status_code == 409


def test_unchanged_knowledge_can_finalize_then_later_change_invalidates(data):
    db, user, contract = data
    _workflow(db, contract)
    result = finalization.finalize_workflow(db, contract.id, user,
                                          _values(finalization.workflow_view(db, contract.id, user)))
    assert result['state'] == 'published'
    revision.bump_knowledge_revision(db)
    db.commit()
    assert finalization.workflow_view(db, contract.id, user)['state'] == 'stale'


def test_revision_change_between_preflight_and_lock_rejects_finalization(data, monkeypatch):
    db, user, contract = data
    _workflow(db, contract)
    values = _values(finalization.workflow_view(db, contract.id, user))
    original = finalization._view
    changed = False

    def change_after_view(*args, **kwargs):
        nonlocal changed
        view = original(*args, **kwargs)
        if not changed:
            changed = True
            with Session(db.get_bind()) as writer:
                revision.bump_knowledge_revision(writer)
                writer.commit()
        return view

    monkeypatch.setattr(finalization, '_view', change_after_view)
    with pytest.raises(HTTPException) as caught:
        finalization.finalize_workflow(db, contract.id, user, values)
    assert caught.value.status_code == 409
    db.rollback()
    assert db.query(AuditWorkflow).one().published_fingerprint == ''


def test_revision_guard_starts_actual_sqlite_transaction(data):
    db, _, _ = data
    db.rollback()
    with db.begin():
        assert revision.lock_knowledge_revision(db, write=False) == 7
        assert db.connection().connection.driver_connection.in_transaction is True


def test_bump_does_not_reuse_stale_singleton_from_session_identity_map(data):
    db, _, _ = data
    cached = db.get(KnowledgeIndexState, 1)
    assert cached.revision == 7
    with Session(db.get_bind()) as writer:
        revision.bump_knowledge_revision(writer)
        writer.commit()
    assert revision.bump_knowledge_revision(db) == 9
    db.commit()


@pytest.mark.parametrize('write, clause', [(False, 'FOR SHARE'), (True, 'FOR UPDATE')])
def test_revision_helper_uses_postgresql_lock_clause(write, clause):
    from sqlalchemy.dialects import postgresql
    statements = []
    fake = SimpleNamespace(
        connection=lambda: SimpleNamespace(dialect=postgresql.dialect()),
        execute=lambda statement: statements.append(str(statement.compile(dialect=postgresql.dialect())))
        or SimpleNamespace(scalar_one_or_none=lambda: 7),
    )
    assert revision.lock_knowledge_revision(fake, write=write) == 7
    assert statements[-1].endswith(clause)


@pytest.mark.parametrize('bound_db', [True, False])
def test_audit_roles_and_deterministic_grounding_share_one_context(data, monkeypatch, bound_db):
    db, _, _ = data
    snapshot = RetrievalSnapshot(7, (), None, (), (), np.empty((0, 0)))
    captures, contexts = [], []
    monkeypatch.setattr(auditor, 'capture_retrieval_snapshot', lambda incoming: captures.append(incoming) or snapshot,
                        raising=False)
    monkeypatch.setattr(auditor, 'get_llm_adapter', lambda: SimpleNamespace())
    monkeypatch.setattr(auditor, 'directed_review', lambda *args, **kwargs: [])
    monkeypatch.setattr(auditor, 'SecondaryReviewer', lambda *a, **k: SimpleNamespace(review=lambda **kw: None))
    monkeypatch.setattr(auditor, 'apply_secondary_decisions', lambda risks, _: (risks, []))

    def agent(*args, **kwargs):
        contexts.append(kwargs.get('retrieval_context'))
        return auditor.AgentAuditResult([], [], 1, 1)

    def deterministic(*args, **kwargs):
        contexts.append(kwargs.get('retrieval_context'))
        return [], []

    monkeypatch.setattr(auditor, '_agent_audit', agent)
    monkeypatch.setattr(auditor, '_deterministic_audit', deterministic)
    audit_db = db if bound_db else None
    result = auditor.audit_contract({}, '第一条 合成合同正文' * 30, db=audit_db,
                                    legal_as_of=date(2026, 11, 1), legal_as_of_source='confirmed_sign_date')
    assert captures == [audit_db]
    assert len(contexts) == 3
    assert contexts[0] is not None and all(context is contexts[0] for context in contexts)
    assert contexts[0].snapshot is snapshot
    assert contexts[0].legal_as_of == date(2026, 11, 1)
    assert result['workflow']['identity']['knowledge_revision'] == 7


def test_grounding_passes_snapshot_and_records_date_even_without_hits(monkeypatch):
    from app.services.rag.snapshot import RetrievalContext
    context = RetrievalContext(RetrievalSnapshot(7, (), None, (), (), np.empty((0, 0))), date(2026, 11, 1))
    seen = []
    monkeypatch.setattr(auditor, 'retrieve', lambda *a, **kw: seen.append(kw) or [])
    risk = auditor._normalize({'category': '违约责任', 'original_text': '违约金为一万元',
                               'level': 'medium', 'risk_reason': '责任不清', 'suggestion': '人工确认'}, 'legal')
    grounded = auditor._ground_risks([risk], contract_text='违约金为一万元', retrieval_context=context)[0]
    assert seen and all(item['snapshot'] is context.snapshot for item in seen)
    assert all(item['as_of'] == date(2026, 11, 1) for item in seen)
    assert grounded['retrieval_attempts']
    assert all(item['knowledge_revision'] == 7 and item['legal_as_of'] == '2026-11-01'
               for item in grounded['retrieval_attempts'])


def test_runner_preserves_stale_result_and_does_not_retry(data, monkeypatch):
    db, user, contract = data
    calls = []
    risk = dict(agent='legal', level='medium', category='合成风险', original_text='合成合同正文',
                basis='待核验', suggestion='人工确认', confidence=50, tier='yellow')
    monkeypatch.setattr(runner, 'extract_document', lambda _: DocumentParseResult(text='合成合同正文' * 50, source='native'))

    def fake_audit(*args, **kwargs):
        calls.append(1)
        assert not db.connection().connection.driver_connection.in_transaction
        db.rollback()
        with Session(db.get_bind()) as writer:
            revision.bump_knowledge_revision(writer)
            writer.commit()
        return dict(risks=[risk], cross_checks=[], issues=[], coverage={'planned': 1, 'completed': 1},
                    workflow={'identity': _identity()})

    monkeypatch.setattr(runner, 'audit_contract', fake_audit)
    result = runner.run_audit(db, contract)
    assert calls == [1]
    assert result['knowledge_stale'] is True
    assert result['status'] == 'review_required'
    assert db.query(Risk).count() == 1
    snapshot = json.loads(db.query(AuditWorkflow).one().snapshot_json)
    assert snapshot['knowledge_stale'] is True
    assert snapshot['identity']['knowledge_revision'] == 7
    assert snapshot['identity']['legal_as_of'] == '2026-11-01'
    assert finalization.workflow_view(db, contract.id, user)['can_finalize'] is False


@pytest.mark.parametrize('script', ['seed_demo', 'seed_knowledge_law'])
def test_seed_scope_change_bumps_revision_in_same_transaction(data, monkeypatch, script):
    import importlib
    import sys
    from app.models.models import KnowledgeChunk
    # 脚本的 Windows 控制台包装与 pytest 捕获无关，导入时跳过包装。
    with monkeypatch.context() as context:
        context.setattr(sys, 'platform', 'linux')
        module = importlib.import_module(f'scripts.{script}')
    db, _, _ = data
    monkeypatch.setattr(module, '_KNOWLEDGE' if script == 'seed_demo' else 'LAW_ITEMS',
                        [('rule', '合成种子规则', '合成种子正文')])
    row = KnowledgeChunk(category='rule', source='合成种子规则', content='合成种子正文',
                         scope_mode='unclassified')
    db.add(row)
    db.commit()
    (module.seed_knowledge if script == 'seed_demo' else module.seed)(db)
    assert revision.current_knowledge_revision(db) == 8
    assert row.scope_mode != 'unclassified'


@pytest.mark.parametrize('script', ['seed_demo', 'seed_knowledge_law'])
def test_seed_keeps_existing_manual_only_scope(data, monkeypatch, script):
    import importlib
    import sys
    from app.models.models import KnowledgeChunk
    with monkeypatch.context() as context:
        context.setattr(sys, 'platform', 'linux')
        module = importlib.import_module(f'scripts.{script}')
    db, _, _ = data
    monkeypatch.setattr(module, '_KNOWLEDGE' if script == 'seed_demo' else 'LAW_ITEMS',
                        [('rule', '合成手工规则', '手工隔离的正文')])
    row = KnowledgeChunk(category='rule', source='合成手工规则', content='手工隔离的正文',
                         scope_mode='manual_only')
    db.add(row)
    db.commit()
    (module.seed_knowledge if script == 'seed_demo' else module.seed)(db)
    assert row.scope_mode == 'manual_only'
    assert revision.current_knowledge_revision(db) == 7


@pytest.mark.parametrize('publish', ['machine', 'finalize'])
def test_revision_lock_is_held_until_result_write(data, monkeypatch, publish):
    from threading import Thread
    db, user, contract = data
    engine = db.get_bind()
    _workflow(db, contract)
    values = _values(finalization.workflow_view(db, contract.id, user))
    blocked = []

    def competing_write():
        with engine.connect().execution_options(isolation_level='AUTOCOMMIT') as connection:
            connection.exec_driver_sql('PRAGMA busy_timeout=20')
            try:
                connection.exec_driver_sql('UPDATE knowledge_index_state SET revision=revision+1 WHERE id=1')
                blocked.append(False)
            except OperationalError:
                blocked.append(True)

    def before_write(connection, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith(('INSERT INTO AUDIT_WORKFLOWS', 'UPDATE AUDIT_WORKFLOWS')):
            assert connection.connection.driver_connection.in_transaction
            thread = Thread(target=competing_write)
            thread.start()
            thread.join(timeout=2)
            assert not thread.is_alive()

    event.listen(engine, 'before_cursor_execute', before_write)
    try:
        if publish == 'finalize':
            finalization.finalize_workflow(db, contract.id, user, values)
        else:
            monkeypatch.setattr(runner, 'extract_document', lambda _: DocumentParseResult(text='合成合同正文' * 50, source='native'))
            monkeypatch.setattr(runner, 'audit_contract', lambda *a, **k: {
                'risks': [], 'cross_checks': [], 'issues': [], 'coverage': {'planned': 1, 'completed': 1},
            })
            runner.run_audit(db, contract)
    finally:
        event.remove(engine, 'before_cursor_execute', before_write)
    assert blocked == [True]
    assert revision.current_knowledge_revision(db) == 7


@pytest.mark.parametrize('tamper', [None, 'token', 'generation', 'missing_job'])
def test_task_execution_fence_is_persisted_and_required_at_finalization(data, monkeypatch, tamper):
    db, user, contract = data
    batch = AuditBatch(owner_id=user.id, department='法务', idempotency_key='合成任务')
    db.add(batch)
    db.flush()
    item = AuditBatchItem(batch_id=batch.id, contract_id=contract.id, filename='合成.txt',
                          status='reviewing', audit_generation=1, execution_token='synthetic-token')
    db.add(item)
    db.commit()
    monkeypatch.setattr(runner, 'extract_document', lambda _: DocumentParseResult(text='合成合同正文' * 50, source='native'))
    monkeypatch.setattr(runner, 'audit_contract', lambda *a, **k: {
        'risks': [], 'cross_checks': [], 'issues': [], 'coverage': {'planned': 1, 'completed': 1},
    })
    runner.run_audit(db, contract, generation=1, batch_item_id=item.id, execution_token='synthetic-token')
    snapshot = json.loads(db.query(AuditWorkflow).one().snapshot_json)
    assert snapshot['execution_fence'] == {'audit_generation': 1, 'audit_job_id': item.id,
                                           'execution_token': 'synthetic-token'}
    result = json.loads(item.result_json)
    assert result['legal_as_of'] == '2026-11-01'
    assert result['legal_as_of_source'] == 'confirmed_sign_date'
    assert result['knowledge_revision'] == 7
    if tamper == 'token':
        result['execution_token'] = 'different-token'
        item.result_json = json.dumps(result)
    elif tamper == 'generation':
        item.audit_generation = 2
    elif tamper == 'missing_job':
        db.delete(item)
    db.commit()
    view = finalization.workflow_view(db, contract.id, user)
    if tamper:
        assert view['state'] == 'stale'
        assert view['can_finalize'] is False
    else:
        assert finalization.finalize_workflow(db, contract.id, user, _values(view))['state'] == 'published'


def test_publish_reloads_job_token_after_validating_commit(data, monkeypatch):
    db, user, contract = data
    db.expire_on_commit = False
    batch = AuditBatch(owner_id=user.id, department='法务', idempotency_key='合成令牌竞争')
    db.add(batch)
    db.flush()
    item = AuditBatchItem(batch_id=batch.id, contract_id=contract.id, filename='合成.txt',
                          status='reviewing', audit_generation=1, execution_token='old-token')
    db.add(item)
    db.commit()
    monkeypatch.setattr(runner, 'extract_document', lambda _: DocumentParseResult(text='合成合同正文' * 50, source='native'))
    monkeypatch.setattr(runner, 'audit_contract', lambda *a, **k: {
        'risks': [], 'cross_checks': [], 'issues': [], 'coverage': {'planned': 1, 'completed': 1},
    })
    original_commit = db.commit

    def rotate_token_after_validation():
        validating = item.status == 'validating'
        original_commit()
        if validating:
            with Session(db.get_bind()) as writer:
                writer.query(AuditBatchItem).filter_by(id=item.id).update({'execution_token': 'new-token'})
                writer.commit()

    monkeypatch.setattr(db, 'commit', rotate_token_after_validation)
    with pytest.raises(runner.StaleAuditRun):
        runner.run_audit(db, contract, generation=1, batch_item_id=item.id, execution_token='old-token')
    db.rollback()
    assert db.query(AuditWorkflow).count() == 0
