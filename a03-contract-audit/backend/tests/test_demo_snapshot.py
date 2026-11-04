"""快照只使用合成 SQLite 与文件，验证离线恢复和失败关闭边界。"""
import hashlib
import importlib.util
import json
import sqlite3
import subprocess
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts/demo_snapshot.py"


def tool():
    assert SCRIPT.is_file(), "缺少已确认的独立快照工具"
    spec = importlib.util.spec_from_file_location("demo_snapshot", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def source(tmp_path, *, empty=False, colocated=False):
    root = tmp_path / "source"
    root.mkdir()
    storage = root / "storage"
    storage.mkdir()
    database = (storage if colocated else root) / "demo.db"
    with sqlite3.connect(database) as db:
        db.executescript("""
            PRAGMA user_version=7;
            CREATE TABLE alembic_version(version_num TEXT PRIMARY KEY);
            INSERT INTO alembic_version VALUES ('synthetic-v1');
            CREATE TABLE contracts(id INTEGER PRIMARY KEY, storage_path TEXT, status TEXT);
            CREATE TABLE rectifications(id INTEGER PRIMARY KEY, evidence_json TEXT);
            CREATE TABLE rectification_events(id INTEGER PRIMARY KEY, snapshot_json TEXT);
            CREATE TABLE risks(id INTEGER PRIMARY KEY, contract_id INTEGER REFERENCES contracts(id));
        """)
        if not empty:
            (storage / "contracts").mkdir()
            (storage / "contracts/original.enc").write_bytes(b"synthetic-encrypted-original")
            (storage / "material.txt").write_text("合成整改凭证", encoding="utf-8")
            (storage / "unreferenced.txt").write_text("完整目录内的其他材料", encoding="utf-8")
            db.executemany("INSERT INTO contracts VALUES (?,?,?)", [
                (1, str(storage / "contracts/original.enc"), "done"),
                (2, str(storage / "material.txt"), "parsed"),
            ])
            db.execute("INSERT INTO rectifications VALUES (1,?)", (json.dumps([
                {"contract_id": 2, "filename": "material.txt", "description": "已提交的真实材料引用"},
                {"path": str(storage / "material.txt")},
            ]),))
            db.execute("INSERT INTO rectification_events VALUES (1,?)", ('{"historical":"不可覆盖"}',))
            db.execute("INSERT INTO risks VALUES (1,1)")
    return database, storage


def read_manifest(snapshot):
    return json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))


def write_manifest(snapshot, manifest):
    (snapshot / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_snapshot_verify_restore_round_trip_relocates_all_file_references(tmp_path):
    module = tool()
    database, storage = source(tmp_path)
    original_database = database.read_bytes()
    snapshot = tmp_path / "snapshot"
    manifest = module.snapshot(database, storage, snapshot)
    assert manifest["database"]["tables"]["contracts"] == 2
    assert manifest["database"]["user_version"] == 7
    assert manifest["database"]["alembic_versions"] == ["synthetic-v1"]
    assert manifest["encryption"]["requires_original_controlled_key"] is True
    assert (snapshot / "storage/unreferenced.txt").read_bytes() == (storage / "unreferenced.txt").read_bytes()
    assert (snapshot / "storage/contracts/original.enc").read_bytes() == (storage / "contracts/original.enc").read_bytes()
    assert module.verify(snapshot) == manifest
    restored = tmp_path / "restored"
    result = module.restore(snapshot, restored)
    assert Path(result["database"]) == restored / "database.sqlite3"
    assert database.read_bytes() == original_database
    with sqlite3.connect(result["database"]) as db:
        assert db.execute("SELECT storage_path FROM contracts ORDER BY id").fetchall() == [
            (str(restored / "storage/contracts/original.enc"),), (str(restored / "storage/material.txt"),),
        ]
        evidence = json.loads(db.execute("SELECT evidence_json FROM rectifications").fetchone()[0])
        assert evidence[0]["contract_id"] == 2
        assert evidence[1]["path"] == str(restored / "storage/material.txt")
        assert db.execute("SELECT snapshot_json FROM rectification_events").fetchone()[0] == '{"historical":"不可覆盖"}'
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_empty_database_and_empty_storage_are_supported(tmp_path):
    module = tool()
    database, storage = source(tmp_path, empty=True)
    manifest = module.snapshot(database, storage, tmp_path / "snapshot")
    assert manifest["database"]["tables"]["contracts"] == 0
    module.restore(tmp_path / "snapshot", tmp_path / "restored")
    completely_empty = tmp_path / "empty.db"
    sqlite3.connect(completely_empty).close()
    assert module.snapshot(completely_empty, storage, tmp_path / "empty-snapshot")["database"]["tables"] == {}


@pytest.mark.parametrize("missing", ["contract", "evidence", "referenced_contract"])
def test_snapshot_rejects_missing_or_external_references(tmp_path, missing):
    module = tool()
    database, storage = source(tmp_path)
    with sqlite3.connect(database) as db:
        if missing == "contract":
            db.execute("UPDATE contracts SET storage_path=? WHERE id=1", (str(storage / "missing.enc"),))
        elif missing == "evidence":
            outside = tmp_path / "outside.txt"
            outside.write_bytes(b"external")
            db.execute("UPDATE rectifications SET evidence_json=?", (json.dumps([{"storage_path": str(outside)}]),))
        else:
            db.execute("UPDATE rectifications SET evidence_json='[{\"contract_id\":999}]'")
    with pytest.raises(ValueError, match="缺失|不存在|范围|引用"):
        module.snapshot(database, storage, tmp_path / "snapshot")
    assert not (tmp_path / "snapshot/manifest.json").exists()


@pytest.mark.parametrize("operation", ["snapshot", "restore"])
def test_existing_target_is_never_overwritten(tmp_path, operation):
    module = tool()
    database, storage = source(tmp_path)
    snapshot = tmp_path / "snapshot"
    module.snapshot(database, storage, snapshot)
    target = tmp_path / "occupied"
    target.mkdir()
    sentinel = target / "keep.txt"
    sentinel.write_bytes(b"untouched")
    with pytest.raises(ValueError, match="存在"):
        if operation == "snapshot":
            module.snapshot(database, storage, target)
        else:
            module.restore(snapshot, target)
    assert sentinel.read_bytes() == b"untouched"
    assert list(target.iterdir()) == [sentinel]


@pytest.mark.parametrize("kind", ["file", "database", "missing", "unlisted"])
def test_verify_rejects_tampering_and_incomplete_inventory(tmp_path, kind):
    module = tool()
    database, storage = source(tmp_path)
    snapshot = tmp_path / "snapshot"
    module.snapshot(database, storage, snapshot)
    if kind == "file":
        (snapshot / "storage/material.txt").write_bytes(b"changed")
    elif kind == "database":
        with sqlite3.connect(snapshot / "database.sqlite3") as db:
            db.execute("UPDATE contracts SET storage_path='outside.txt' WHERE id=1")
    elif kind == "missing":
        manifest = read_manifest(snapshot)
        manifest["files"].append({"path": "storage/missing.txt", "size": 0, "sha256": "0" * 64})
        write_manifest(snapshot, manifest)
    else:
        (snapshot / "extra.txt").write_bytes(b"not-listed")
    with pytest.raises(ValueError, match="哈希|清单|缺失|不存在|大小"):
        module.verify(snapshot)
    with pytest.raises(ValueError):
        module.restore(snapshot, tmp_path / "restored")
    assert not (tmp_path / "restored").exists()


@pytest.mark.parametrize("reference", ["contract", "rectification"])
def test_manifest_cannot_redirect_existing_reference_to_another_included_file(tmp_path, reference):
    module = tool()
    database, storage = source(tmp_path)
    snapshot = tmp_path / "snapshot"
    module.snapshot(database, storage, snapshot)
    manifest = read_manifest(snapshot)
    if reference == "contract":
        manifest["references"]["contracts"][0]["relative"] = "material.txt"
    else:
        manifest["references"]["rectifications"][0]["paths"][0]["relative"] = "contracts/original.enc"
    write_manifest(snapshot, manifest)
    with pytest.raises(ValueError, match="映射|引用|基准"):
        module.verify(snapshot)
    with pytest.raises(ValueError, match="映射|引用|基准"):
        module.restore(snapshot, tmp_path / "restored")
    assert not (tmp_path / "restored").exists()


@pytest.mark.parametrize("basis", [None, {}, {"flavor": [], "path": "C:/storage"},
                                   {"flavor": "windows", "path": "C:storage"},
                                   {"flavor": "posix", "path": "/old/../storage"}])
def test_manifest_requires_valid_source_storage_basis_even_without_references(tmp_path, basis):
    module = tool()
    database, storage = source(tmp_path, empty=True)
    snapshot = tmp_path / "snapshot"
    module.snapshot(database, storage, snapshot)
    manifest = read_manifest(snapshot)
    manifest["source_storage"] = basis
    write_manifest(snapshot, manifest)
    with pytest.raises(ValueError, match="基准"):
        module.restore(snapshot, tmp_path / "restored")
    assert not (tmp_path / "restored").exists()


def test_legacy_v1_manifest_is_rejected_without_guessing_reference_basis(tmp_path):
    module = tool()
    database, storage = source(tmp_path, empty=True)
    snapshot = tmp_path / "snapshot"
    module.snapshot(database, storage, snapshot)
    manifest = read_manifest(snapshot)
    manifest["version"] = 1
    manifest.pop("source_storage", None)
    write_manifest(snapshot, manifest)
    with pytest.raises(ValueError, match="版本"):
        module.verify(snapshot)


@pytest.mark.parametrize("flavor,original_root", [
    ("windows", PureWindowsPath("Z:/unmounted-original-source/Storage")),
    ("windows", PureWindowsPath("//unmounted-original-source/share/Storage")),
    ("posix", PurePosixPath("/unmounted-original-source/Storage")),
])
def test_foreign_source_paths_restore_without_accessing_original_storage(tmp_path, monkeypatch, flavor, original_root):
    module = tool()
    database, storage = source(tmp_path)
    snapshot = tmp_path / "snapshot"
    module.snapshot(database, storage, snapshot)
    manifest = read_manifest(snapshot)
    assert manifest["version"] == 2
    manifest["source_storage"] = {"flavor": flavor, "path": original_root.as_posix()}
    with sqlite3.connect(snapshot / "database.sqlite3") as db:
        for entry in manifest["references"]["contracts"]:
            original = str(original_root / entry["relative"])
            entry["original"] = original.swapcase() if flavor == "windows" else original
            db.execute("UPDATE contracts SET storage_path=? WHERE id=?", (entry["original"], entry["id"]))
        for row in manifest["references"]["rectifications"]:
            evidence = json.loads(db.execute("SELECT evidence_json FROM rectifications WHERE id=?", (row["id"],)).fetchone()[0])
            for entry in row["paths"]:
                entry["original"] = str(original_root / entry["relative"])
                parent = evidence
                for key in entry["pointer"][:-1]:
                    parent = parent[key]
                parent[entry["pointer"][-1]] = entry["original"]
            db.execute("UPDATE rectifications SET evidence_json=? WHERE id=?", (json.dumps(evidence), row["id"]))
    database_file = snapshot / "database.sqlite3"
    record = next(entry for entry in manifest["files"] if entry["path"] == "database.sqlite3")
    record.update(size=database_file.stat().st_size, sha256=hashlib.sha256(database_file.read_bytes()).hexdigest())
    write_manifest(snapshot, manifest)
    original_absolute = module._absolute

    def no_historical_access(path):
        assert "unmounted-original-source" not in str(path).lower(), "禁止访问历史源路径"
        return original_absolute(path)

    monkeypatch.setattr(module, "_absolute", no_historical_access)
    assert module.verify(snapshot) == manifest
    result = module.restore(snapshot, tmp_path / "restored")
    with sqlite3.connect(result["database"]) as db:
        restored_original = Path(db.execute("SELECT storage_path FROM contracts WHERE id=1").fetchone()[0])
        assert restored_original.read_bytes() == b"synthetic-encrypted-original"
        evidence = json.loads(db.execute("SELECT evidence_json FROM rectifications").fetchone()[0])
        assert Path(evidence[1]["path"]).read_text(encoding="utf-8") == "合成整改凭证"


@pytest.mark.parametrize("unsafe", ["../outside", "/absolute", "C:/absolute", "storage/../../outside", "storage\\outside", "storage/a:stream",
                                    "storage/.. /outside", "storage/CON", "storage/a."])
def test_manifest_path_escape_is_rejected_before_restore_writes(tmp_path, unsafe):
    module = tool()
    database, storage = source(tmp_path, empty=True)
    snapshot = tmp_path / "snapshot"
    module.snapshot(database, storage, snapshot)
    manifest = read_manifest(snapshot)
    manifest["files"].append({"path": unsafe, "size": 0, "sha256": "0" * 64})
    write_manifest(snapshot, manifest)
    with pytest.raises(ValueError, match="路径|清单"):
        module.restore(snapshot, tmp_path / "restored")
    assert not (tmp_path / "restored").exists()


def test_source_storage_and_snapshot_targets_must_not_be_nested(tmp_path):
    module = tool()
    database, storage = source(tmp_path)
    with pytest.raises(ValueError, match="嵌套|范围"):
        module.snapshot(database, storage, storage / "snapshot")
    snapshot = tmp_path / "snapshot"
    module.snapshot(database, storage, snapshot)
    with pytest.raises(ValueError, match="嵌套|范围"):
        module.restore(snapshot, snapshot / "restored")


def test_snapshot_can_be_restored_without_original_files_and_preserves_empty_directories(tmp_path):
    module = tool()
    database, storage = source(tmp_path)
    (storage / "empty/subdirectory").mkdir(parents=True)
    snapshot = tmp_path / "snapshot"
    module.snapshot(database, storage, snapshot)
    # 更改源文件，证明校验和恢复完全由快照自身完成。
    (storage / "material.txt").write_text("源文件已变化", encoding="utf-8")
    module.restore(snapshot, tmp_path / "restored")
    assert (tmp_path / "restored/storage/material.txt").read_text(encoding="utf-8") == "合成整改凭证"
    assert (tmp_path / "restored/storage/empty/subdirectory").is_dir()


@pytest.mark.parametrize("corrupt", ["references", "reference_item", "identity", "database", "directory"])
def test_invalid_manifest_structure_fails_closed_before_writing(tmp_path, corrupt):
    module = tool()
    database, storage = source(tmp_path, empty=True)
    snapshot = tmp_path / "snapshot"
    module.snapshot(database, storage, snapshot)
    manifest = read_manifest(snapshot)
    if corrupt == "references":
        manifest["references"] = {"contracts": None, "rectifications": []}
    elif corrupt == "reference_item":
        manifest["references"] = {"contracts": [None], "rectifications": []}
    elif corrupt == "identity":
        manifest["demo_identity"] = {"demo_id": 123}
    elif corrupt == "database":
        manifest["database"] = None
    else:
        manifest["directories"] = ["../escape"]
    write_manifest(snapshot, manifest)
    with pytest.raises(ValueError):
        module.restore(snapshot, tmp_path / "restored")
    assert not (tmp_path / "restored").exists()


def test_relative_references_are_confined_to_explicit_storage(tmp_path):
    module = tool()
    database, storage = source(tmp_path)
    with sqlite3.connect(database) as db:
        db.execute("UPDATE contracts SET storage_path='storage/material.txt' WHERE id=2")
    manifest = module.snapshot(database, storage, tmp_path / "snapshot")
    assert manifest["references"]["contracts"][1]["relative"] == "material.txt"
    module.restore(tmp_path / "snapshot", tmp_path / "restored")
    with sqlite3.connect(database) as db:
        db.execute("UPDATE contracts SET storage_path='../outside.txt' WHERE id=2")
    with pytest.raises(ValueError, match="范围"):
        module.snapshot(database, storage, tmp_path / "unsafe-snapshot")


def test_referenced_secret_file_fails_instead_of_creating_partial_snapshot(tmp_path):
    module = tool()
    database, storage = source(tmp_path)
    (storage / "private.key").write_bytes(b"synthetic-key")
    with sqlite3.connect(database) as db:
        db.execute("UPDATE contracts SET storage_path=? WHERE id=2", (str(storage / "private.key"),))
    with pytest.raises(ValueError, match="排除项"):
        module.snapshot(database, storage, tmp_path / "snapshot")
    assert not (tmp_path / "snapshot").exists()


def test_storage_changes_during_copy_fail_instead_of_silently_omitting_files(tmp_path, monkeypatch):
    module = tool()
    database, storage = source(tmp_path)
    original_copy = module._copy
    changed = False

    def changing_copy(incoming, outgoing):
        nonlocal changed
        original_copy(incoming, outgoing)
        if not changed:
            changed = True
            (storage / "new-material.txt").write_bytes(b"created-during-snapshot")

    monkeypatch.setattr(module, "_copy", changing_copy)
    with pytest.raises(ValueError, match="变化"):
        module.snapshot(database, storage, tmp_path / "snapshot")
    assert not (tmp_path / "snapshot/manifest.json").exists()


def test_colocated_database_wal_and_secrets_are_excluded(tmp_path):
    module = tool()
    database, storage = source(tmp_path, colocated=True)
    (storage / ".env").write_text("synthetic-secret", encoding="utf-8")
    (storage / "file.key").write_text("synthetic-key", encoding="utf-8")
    (storage / ".env.local").write_text("synthetic-secret", encoding="utf-8")
    with sqlite3.connect(database) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("INSERT INTO contracts VALUES (3,?,'purged')", ("",))
        db.commit()
        snapshot = tmp_path / "snapshot"
        module.snapshot(database, storage, snapshot)
    copied = {entry["path"] for entry in read_manifest(snapshot)["files"]}
    assert "storage/material.txt" in copied
    assert not any(name.endswith((".db", "-wal", "-shm", ".key", ".env", ".env.local")) for name in copied)
    assert module.verify(snapshot)["database"]["tables"]["contracts"] == 3


def test_foreign_key_violation_is_not_restorable_even_if_hash_is_updated(tmp_path):
    module = tool()
    database, storage = source(tmp_path)
    snapshot = tmp_path / "snapshot"
    module.snapshot(database, storage, snapshot)
    with sqlite3.connect(snapshot / "database.sqlite3") as db:
        db.execute("UPDATE risks SET contract_id=999")
    manifest = read_manifest(snapshot)
    entry = next(item for item in manifest["files"] if item["path"] == "database.sqlite3")
    entry["sha256"] = hashlib.sha256((snapshot / "database.sqlite3").read_bytes()).hexdigest()
    entry["size"] = (snapshot / "database.sqlite3").stat().st_size
    write_manifest(snapshot, manifest)
    with pytest.raises(ValueError, match="外键"):
        module.restore(snapshot, tmp_path / "restored")
    assert not (tmp_path / "restored").exists()


def test_valid_isolated_demo_identity_survives_restore(tmp_path):
    module = tool()
    database, storage = source(tmp_path, empty=True)
    identity = {"kind": "a03-isolated-demo", "version": 1, "demo_id": "5a241002-3ba7-43f9-b46c-41328bc46634", "database_name": database.name}
    with sqlite3.connect(database) as db:
        db.executescript("CREATE TABLE demo_database_identity(singleton INTEGER PRIMARY KEY, demo_id TEXT, kind TEXT, version INTEGER);")
        db.execute("INSERT INTO demo_database_identity VALUES(1,?,?,?)", (identity["demo_id"], identity["kind"], 1))
    database.with_name(database.name + ".demo.json").write_text(json.dumps(identity), encoding="utf-8")
    module.snapshot(database, storage, tmp_path / "snapshot")
    result = module.restore(tmp_path / "snapshot", tmp_path / "restored")
    marker = json.loads(Path(result["database"] + ".demo.json").read_text(encoding="utf-8"))
    assert marker == {**identity, "database_name": "database.sqlite3"}


def test_symlink_storage_is_rejected_when_platform_permits_it(tmp_path):
    module = tool()
    database, storage = source(tmp_path, empty=True)
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"external")
    try:
        (storage / "linked.txt").symlink_to(outside)
    except OSError:
        pytest.skip("当前 Windows 账户没有创建符号链接权限")
    with pytest.raises(ValueError, match="符号链接|重解析"):
        module.snapshot(database, storage, tmp_path / "snapshot")


def test_cli_requires_explicit_sources_and_has_no_app_import(tmp_path):
    module = tool()
    database, storage = source(tmp_path, empty=True)
    snapshot = tmp_path / "snapshot"
    outcome = subprocess.run([sys.executable, str(SCRIPT), "snapshot", "--database", str(database),
                              "--storage", str(storage), "--target", str(snapshot)],
                             cwd=tmp_path, capture_output=True, text=True, encoding="utf-8")
    assert outcome.returncode == 0, outcome.stderr
    assert json.loads(outcome.stdout)["database"]["tables"]["contracts"] == 0
    missing = subprocess.run([sys.executable, str(SCRIPT), "snapshot", "--target", str(tmp_path / "unused")],
                             cwd=tmp_path, capture_output=True, text=True, encoding="utf-8")
    assert missing.returncode == 2
    assert "--database" in missing.stderr and "--storage" in missing.stderr
    assert not any(name.startswith("app.") for name in module.__dict__)
