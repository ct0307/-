"""SQLite应用连接必须执行外键约束，测试不打开业务数据库。"""
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool

from app.db import session


def test_application_engine_registers_the_sqlite_listener():
    if session.engine.dialect.name != "sqlite":
        pytest.skip("当前应用连接不是SQLite")
    listener = getattr(session, "_enable_sqlite_foreign_keys", None)
    assert listener is not None
    assert event.contains(session.engine, "connect", listener)


def test_sqlite_foreign_keys_are_enabled_for_each_connection(tmp_path):
    engine = create_engine(f"sqlite:///{(tmp_path / 'isolated.db').as_posix()}", poolclass=NullPool)
    listener = getattr(session, "_enable_sqlite_foreign_keys", None)
    assert listener is not None, "应用缺少SQLite连接外键初始化"
    event.listen(engine, "connect", listener)
    try:
        with engine.begin() as connection:
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
            connection.exec_driver_sql("CREATE TABLE parents (id INTEGER PRIMARY KEY)")
            connection.exec_driver_sql("CREATE TABLE children (id INTEGER PRIMARY KEY, parent_id INTEGER REFERENCES parents(id))")
        with engine.begin() as connection:
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
            with pytest.raises(IntegrityError):
                connection.exec_driver_sql("INSERT INTO children (id, parent_id) VALUES (1, 404)")
    finally:
        engine.dispose()
