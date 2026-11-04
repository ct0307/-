"""演示入口必须显式隔离，合成占位数据不得写入同名真实合同。"""
import importlib
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.fixture
def scripts(monkeypatch, tmp_path):
    # 首次配置导入只允许看到临时目录，避免读取项目真实 .env。
    monkeypatch.chdir(tmp_path)
    return (
        importlib.import_module("scripts.seed_demo"),
        importlib.import_module("scripts.seed_demo_elements"),
    )


@pytest.fixture
def db(scripts, tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session
    from app.db.session import Base

    engine = create_engine(f"sqlite:///{(tmp_path / 'fixture.db').as_posix()}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def load_guard(monkeypatch, tmp_path):
    assert importlib.util.find_spec("scripts.demo_guard"), "缺少独立演示库准入工具"
    guard = importlib.import_module("scripts.demo_guard")
    monkeypatch.setattr(guard, "PROJECT_ROOT", tmp_path)
    monkeypatch.delenv("APP_ENV", raising=False)
    return guard


@pytest.mark.parametrize("script_index", [0, 1])
def test_cli_requires_explicit_database_before_database_access(scripts, monkeypatch, script_index):
    module = scripts[script_index]

    def forbidden(*args, **kwargs):
        pytest.fail("缺少显式演示库时不得访问业务数据库")

    monkeypatch.setattr(module, "SessionLocal", forbidden, raising=False)
    monkeypatch.setattr(module, "init_db", forbidden, raising=False)
    with pytest.raises(SystemExit) as error:
        module.main([])
    assert error.value.code == 2


def test_new_demo_database_requires_explicit_initialization(monkeypatch, tmp_path):
    guard = load_guard(monkeypatch, tmp_path)
    path = tmp_path / "outputs/demo/run/a03_demo.db"
    with pytest.raises(ValueError, match="初始化"):
        with guard.demo_session(path):
            pytest.fail("未初始化的演示库不应打开")
    assert not path.exists()


@pytest.mark.parametrize("relative", ["storage/a03_dev.db", "outputs/demo-other/demo.db", "outputs/demo/../real.db"])
def test_database_outside_demo_directory_is_rejected(monkeypatch, tmp_path, relative):
    guard = load_guard(monkeypatch, tmp_path)
    path = tmp_path / relative
    with pytest.raises(ValueError, match="outputs/demo"):
        with guard.demo_session(path, initialize=True):
            pytest.fail("不得打开演示目录外的数据库")
    assert not path.exists()


def test_unknown_existing_database_is_never_adopted(monkeypatch, tmp_path):
    guard = load_guard(monkeypatch, tmp_path)
    path = tmp_path / "outputs/demo/unknown.db"
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE real_data (value TEXT)")
        connection.execute("INSERT INTO real_data VALUES ('原始数据')")
    original = path.read_bytes()
    with pytest.raises(ValueError, match="标记|未知"):
        with guard.demo_session(path, initialize=True):
            pytest.fail("不得接管未知数据库")
    assert path.read_bytes() == original


@pytest.mark.parametrize("environment", ["prod", "production", "PROD"])
def test_production_environment_is_rejected_before_writes(monkeypatch, tmp_path, environment):
    guard = load_guard(monkeypatch, tmp_path)
    monkeypatch.setenv("APP_ENV", environment)
    path = tmp_path / "outputs/demo/run/demo.db"
    with pytest.raises(ValueError, match="生产"):
        with guard.demo_session(path, initialize=True):
            pytest.fail("生产环境不得灌演示数据")
    assert not path.exists()


def test_marked_demo_database_can_be_reopened(monkeypatch, tmp_path):
    guard = load_guard(monkeypatch, tmp_path)
    path = tmp_path / "outputs/demo/run/demo.db"
    with guard.demo_session(path, initialize=True) as session:
        from app.models.models import User
        session.add(User(username="独立用户", password_hash="测试", role="legal"))
        session.commit()
    marker = path.with_name(path.name + ".demo.json")
    data = json.loads(marker.read_text(encoding="utf-8"))
    assert data["kind"] == "a03-isolated-demo"
    assert data["database_name"] == path.name
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT demo_id FROM demo_database_identity").fetchone() == (data["demo_id"],)
    with guard.demo_session(path) as session:
        assert session.query(User).one().username == "独立用户"


def test_sidecar_alone_cannot_mark_an_unknown_database(monkeypatch, tmp_path):
    guard = load_guard(monkeypatch, tmp_path)
    path = tmp_path / "outputs/demo/unknown.db"
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE real_data (value TEXT)")
    marker = path.with_name(path.name + ".demo.json")
    marker.write_text(json.dumps({"kind": "a03-isolated-demo", "version": 1,
                                  "demo_id": "伪造标记", "database_name": path.name}), encoding="utf-8")
    original = path.read_bytes()
    with pytest.raises(ValueError, match="标记|身份"):
        with guard.demo_session(path):
            pytest.fail("旁路标记不得将未知库转为演示库")
    assert path.read_bytes() == original


def test_mismatched_identity_is_rejected(monkeypatch, tmp_path):
    guard = load_guard(monkeypatch, tmp_path)
    path = tmp_path / "outputs/demo/run/demo.db"
    with guard.demo_session(path, initialize=True):
        pass
    marker = path.with_name(path.name + ".demo.json")
    data = json.loads(marker.read_text(encoding="utf-8"))
    data["demo_id"] = "其它演示库"
    marker.write_text(json.dumps(data), encoding="utf-8")
    original = path.read_bytes()
    with pytest.raises(ValueError, match="标记|身份"):
        with guard.demo_session(path):
            pytest.fail("身份不一致时不得打开演示库")
    assert path.read_bytes() == original


def test_demo_directory_dotenv_is_rejected(monkeypatch, tmp_path):
    guard = load_guard(monkeypatch, tmp_path)
    path = tmp_path / "outputs/demo/run/demo.db"
    path.parent.mkdir(parents=True)
    (path.parent / ".env").write_text("APP_ENV=prod", encoding="utf-8")
    with pytest.raises(ValueError, match=".env"):
        with guard.demo_session(path, initialize=True):
            pytest.fail("不得从演示目录隐式读取配置")
    assert not path.exists()


def test_initialize_only_creates_accounts_and_dictionaries(scripts, monkeypatch, tmp_path, capsys):
    load_guard(monkeypatch, tmp_path)
    path = tmp_path / "outputs/demo/empty/demo.db"
    args = ["--demo-database", str(path), "--initialize-demo", "--initialize-only"]
    scripts[0].main(args)
    scripts[0].main(args)
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT username FROM users ORDER BY username").fetchall() == [
            ("admin",), ("business",), ("finance",), ("legal",)]
        assert connection.execute("SELECT COUNT(*) FROM lookup_items").fetchone()[0] > 0
        for table in ("contracts", "risks", "llm_call_logs", "knowledge_chunks", "rectifications"):
            assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)
    assert "演示" in capsys.readouterr().out


def test_synthetic_contract_deduplication_does_not_consume_real_names(scripts, db):
    from app.models.models import Contract, User
    module = scripts[0]
    uploader = User(username="测试", password_hash="测试", role="legal")
    db.add(uploader)
    db.flush()
    filename = module._CONTRACTS[0][0]
    real = Contract(filename=filename, storage_path="storage/real/original.pdf", uploaded_by=uploader.id)
    db.add(real)
    db.commit()
    assert module.seed_contracts_and_risks(db, uploader)[0] == len(module._CONTRACTS)
    assert db.query(Contract).filter(Contract.filename == filename).count() == 2
    assert real.storage_path == "storage/real/original.pdf"
    assert real.status == "uploaded"
    assert module.seed_contracts_and_risks(db, uploader) == (0, 0)


def test_elements_fill_only_exact_synthetic_records(scripts, db):
    from app.models.models import Contract, User
    module = scripts[1]
    assert hasattr(module, "seed_elements"), "要素填充应能对传入的临时数据库独立验证"
    uploader = User(username="测试", password_hash="测试", role="legal")
    db.add(uploader)
    db.flush()
    filename = next(iter(module._DEMO_ELEMENTS))
    rows = [
        Contract(filename=filename, storage_path="storage/real/original.pdf", uploaded_by=uploader.id),
        Contract(filename=filename, storage_path=f"storage/demo/{filename}", uploaded_by=uploader.id),
        Contract(filename=filename, storage_path=f"storage/demo/../real/{filename}", uploaded_by=uploader.id),
    ]
    db.add_all(rows)
    db.commit()
    assert module.seed_elements(db) == (1, 0)
    assert rows[0].elements_json == "{}"
    assert rows[2].elements_json == "{}"
    assert json.loads(rows[1].elements_json)["party_a"]
    assert module.seed_elements(db) == (0, 1)


def test_import_and_cli_initialization_do_not_load_launch_directory_dotenv(tmp_path):
    backend = Path(__file__).resolve().parents[1]
    launch = tmp_path / "launch"
    launch.mkdir()
    # 如果脚本隐式读取此配置，APP_ENV 校验或模型配置导入必然失败。
    (launch / ".env").write_text("APP_ENV=prod\nDB_BACKEND=postgres\nPOSTGRES_PORT=不是数字\n", encoding="utf-8")
    path = tmp_path / "outputs/demo/empty/demo.db"
    environment = os.environ.copy()
    environment.update({"PYTHONPATH": str(backend), "PYTHONUTF8": "1", "APP_ENV": "dev"})
    program = """
import sys
from pathlib import Path
from scripts import demo_guard, seed_demo, seed_demo_elements
assert 'app.core.config' not in sys.modules, '导入脚本不得读取应用配置'
demo_guard.PROJECT_ROOT = Path(sys.argv[1])
seed_demo.main(['--demo-database', sys.argv[2], '--initialize-demo', '--initialize-only'])
from app.core.config import settings
assert settings.APP_ENV == 'dev'
assert settings.DB_BACKEND == 'sqlite'
assert Path(settings.SQLITE_PATH) == Path(sys.argv[2])
"""
    result = subprocess.run([sys.executable, "-c", program, str(tmp_path), str(path)],
                            cwd=launch, env=environment, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM contracts").fetchone() == (0,)


def test_full_synthetic_seed_is_explicitly_labeled_and_repeatable(scripts, monkeypatch, tmp_path, capsys):
    load_guard(monkeypatch, tmp_path)
    path = tmp_path / "outputs/demo/synthetic/demo.db"
    scripts[0].main(["--demo-database", str(path), "--initialize-demo"])
    scripts[1].main(["--demo-database", str(path)])
    scripts[0].main(["--demo-database", str(path)])
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM contracts").fetchone() == (12,)
        assert connection.execute("SELECT DISTINCT mode FROM llm_call_logs").fetchall() == [("demo",)]
        assert connection.execute("SELECT COUNT(*) FROM audit_workflows").fetchone() == (0,)
        assert connection.execute("SELECT COUNT(*) FROM contracts WHERE requires_review = 1").fetchone() == (12,)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    output = capsys.readouterr().out
    assert "不能作为机器成功审查或性能测量证据" in output


def test_cli_synthetic_seed_does_not_attach_logs_or_elements_to_real_names(scripts, monkeypatch, tmp_path):
    guard = load_guard(monkeypatch, tmp_path)
    path = tmp_path / "outputs/demo/mixed/demo.db"
    scripts[0].main(["--demo-database", str(path), "--initialize-demo", "--initialize-only"])
    with guard.demo_session(path) as session:
        from app.models.models import Contract, User
        uploader = session.query(User).filter(User.username == "legal").one()
        real = Contract(filename=scripts[0]._CONTRACTS[0][0], storage_path="storage/real/original.pdf",
                        uploaded_by=uploader.id)
        session.add(real)
        session.commit()
        real_id = real.id
    scripts[0].main(["--demo-database", str(path)])
    scripts[1].main(["--demo-database", str(path)])
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT status, elements_json FROM contracts WHERE id=?", (real_id,)).fetchone() == (
            "uploaded", "{}")
        assert connection.execute("SELECT COUNT(*) FROM risks WHERE contract_id=?", (real_id,)).fetchone() == (0,)
        assert connection.execute("SELECT COUNT(*) FROM llm_call_logs WHERE contract_id=?", (real_id,)).fetchone() == (0,)
