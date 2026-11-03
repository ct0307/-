"""知识库写入修订号：与知识库变更共用同一数据库事务。"""
from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.models import KnowledgeIndexState


def current_knowledge_revision(db: Session) -> int:
    """只读当前修订号；测试库或旧库缺少单例行时视为 0。"""
    revision = db.execute(
        select(KnowledgeIndexState.revision).where(KnowledgeIndexState.id == 1)
    ).scalar_one_or_none()
    return int(revision or 0)


def lock_knowledge_revision(db: Session, *, write: bool = False) -> int:
    """在调用方事务内锁修订单例；必须先于知识、合同和任务行访问。

    SQLite 默认驱动的 SELECT 不启动物理事务，故显式 BEGIN；写入口
    先取得保留写锁，避免先读后升级时把不同修订的数据混进同一快照。
    PostgreSQL 的共享/排他行锁均在调用方 commit/rollback 时释放。
    """
    connection = db.connection()
    dialect = connection.dialect.name
    if dialect == 'sqlite':
        driver = connection.connection.driver_connection
        if not driver.in_transaction:
            connection.exec_driver_sql('BEGIN IMMEDIATE' if write else 'BEGIN')
        if write:
            connection.execute(update(KnowledgeIndexState).where(
                KnowledgeIndexState.id == 1
            ).values(revision=KnowledgeIndexState.revision))
    statement = select(KnowledgeIndexState.revision).where(KnowledgeIndexState.id == 1)
    if dialect == 'postgresql':
        # 首次创建数据库时也必须有可锁的单例行；冲突由数据库串行化。
        from sqlalchemy.dialects.postgresql import insert
        db.execute(insert(KnowledgeIndexState).values(id=1, revision=0).on_conflict_do_nothing(index_elements=['id']))
        statement = statement.with_for_update(read=not write)
    value = db.execute(statement).scalar_one_or_none()
    if value is None and write:
        db.add(KnowledgeIndexState(id=1, revision=0))
        db.flush()
    return int(value or 0)


def revision_matches(expected: object, actual: int) -> bool:
    """缺失、布尔或非法历史修订号都不能视为当前有效。"""
    return type(expected) is int and expected >= 0 and expected == actual


def bump_knowledge_revision(db: Session) -> int:
    """在当前事务中递增修订号，调用方负责最终 commit/rollback。"""
    lock_knowledge_revision(db, write=True)
    row = db.execute(
        select(KnowledgeIndexState)
        .where(KnowledgeIndexState.id == 1)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if row is None:
        row = KnowledgeIndexState(id=1, revision=0)
        db.add(row)
        db.flush()
    row.revision = int(row.revision) + 1
    db.flush()
    return int(row.revision)
