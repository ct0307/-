"""仅为显式指定、带双重标记的独立 SQLite 演示库提供会话。"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEMO_KIND = "a03-isolated-demo"
DEMO_VERSION = 1


def _check_environment() -> None:
    loaded_config = sys.modules.get("app.core.config")
    loaded_settings = getattr(loaded_config, "settings", None)
    environments = (os.environ.get("APP_ENV", ""), getattr(loaded_settings, "APP_ENV", ""))
    if any(str(value).strip().lower() in {"prod", "production"} for value in environments):
        raise ValueError("生产环境禁止初始化或写入演示数据")


def _database_path(database: str | Path) -> Path:
    if not str(database).strip():
        raise ValueError("必须显式指定演示数据库路径")
    path = Path(database).expanduser().resolve()
    demo_root = (PROJECT_ROOT / "outputs/demo").resolve()
    if not path.is_relative_to(demo_root) or path == demo_root or path.suffix.lower() not in {".db", ".sqlite", ".sqlite3"}:
        raise ValueError("演示数据库必须是项目 outputs/demo/ 下的独立 SQLite 文件")
    if (path.parent / ".env").exists():
        raise ValueError("演示目录不得包含 .env；请仅通过当前进程环境变量传入配置")
    return path


def _verify_identity(path: Path, marker: Path) -> None:
    try:
        if not path.is_file() or not marker.is_file() or marker.is_symlink():
            raise ValueError("缺少演示标记，拒绝接管未知数据库")
        if path.stat().st_nlink != 1 or marker.stat().st_nlink != 1:
            raise ValueError("演示数据库和标记不得与其他文件共享硬链接")
        identity = json.loads(marker.read_text(encoding="utf-8"))
        if (identity.get("kind") != DEMO_KIND or identity.get("version") != DEMO_VERSION
                or identity.get("database_name") != path.name or not identity.get("demo_id")):
            raise ValueError("演示标记无效或数据库名称不匹配")
        with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as connection:
            rows = connection.execute(
                "SELECT singleton, demo_id, kind, version FROM demo_database_identity"
            ).fetchall()
        if rows != [(1, identity["demo_id"], DEMO_KIND, DEMO_VERSION)]:
            raise ValueError("数据库内身份与演示标记不匹配")
    except (OSError, sqlite3.Error, json.JSONDecodeError, AttributeError) as error:
        raise ValueError("无法验证独立演示库身份标记，拒绝写入") from error


def _initialize_identity(path: Path, marker: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    identity = {"kind": DEMO_KIND, "version": DEMO_VERSION,
                "demo_id": str(uuid4()), "database_name": path.name}
    # 排他创建；即使另一进程抢先创建，也绝不覆盖已有数据库或标记。
    try:
        with path.open("xb"):
            pass
        with sqlite3.connect(path) as connection:
            connection.execute("""CREATE TABLE demo_database_identity (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                demo_id TEXT NOT NULL, kind TEXT NOT NULL, version INTEGER NOT NULL
            )""")
            connection.execute("INSERT INTO demo_database_identity VALUES (1, ?, ?, ?)",
                               (identity["demo_id"], DEMO_KIND, DEMO_VERSION))
        with marker.open("x", encoding="utf-8") as output:
            json.dump(identity, output, ensure_ascii=False, indent=2)
    except FileExistsError as error:
        raise ValueError("数据库或标记已存在，拒绝覆盖；请使用新的独立演示路径") from error


@contextmanager
def _demo_import_environment(path: Path):
    """首次导入应用前绑定演示路径，避开工作目录中的真实 .env。"""
    previous_cwd = Path.cwd()
    overrides = {"DB_BACKEND": "sqlite", "SQLITE_PATH": str(path),
                 "STORAGE_DIR": str(path.parent / "storage")}
    previous = {name: os.environ.get(name) for name in overrides}
    try:
        os.environ.update(overrides)
        os.chdir(path.parent)
        yield
    finally:
        os.chdir(previous_cwd)
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


@contextmanager
def demo_session(database: str | Path, *, initialize: bool = False):
    """新库需显式初始化；复跑需旁路 manifest 与库内标记一致。"""
    _check_environment()
    path = _database_path(database)
    marker = path.with_name(path.name + ".demo.json")
    is_new = not path.exists()
    if is_new:
        if not initialize:
            raise ValueError("演示库尚未初始化，请显式使用 --initialize-demo 创建新库")
        if marker.exists():
            raise ValueError("数据库缺失但演示标记已存在，拒绝覆盖未知状态")
        _initialize_identity(path, marker)
    _verify_identity(path, marker)
    with _demo_import_environment(path):
        from sqlalchemy import create_engine, event
        from sqlalchemy.engine import URL
        from sqlalchemy.orm import sessionmaker
        from app.db.session import Base
        from app.models import models  # noqa: F401，注册全部现有表结构

        engine = create_engine(URL.create("sqlite", database=str(path)),
                               connect_args={"timeout": 5})

        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _record):
            connection.execute("PRAGMA foreign_keys=ON")

        try:
            if is_new:
                Base.metadata.create_all(engine)
            with sessionmaker(bind=engine, autoflush=False)() as session:
                yield session
        finally:
            engine.dispose()
