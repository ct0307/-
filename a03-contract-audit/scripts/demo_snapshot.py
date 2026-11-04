"""显式 SQLite/存储目录的离线快照；不加载应用配置，不覆盖现有目录。

运行示例见 --help。相对文件引用按 --storage 解析，也接受带存储目录名的路径。
数据库通过只读连接及 SQLite backup API 一致复制；文件复制期间应暂停写入。
SHA256 用于发现损坏，不提供来源认证。加密文件保持原始字节，密钥须另行受控保管。
清单v2记录源storage词法基准；v1缺少引用绑定信息，必须重新制作快照。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import ntpath
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import posixpath
import re
import shutil
import sqlite3
import stat
import sys
from contextlib import closing
from datetime import datetime, timezone
import uuid


FORMAT_VERSION = 2
DATABASE_NAME = "database.sqlite3"
MANIFEST_NAME = "manifest.json"
PATH_KEYS = {"path", "storage_path", "file_path"}


def _no_links(path: Path) -> None:
    """同时拒绝 Windows junction 等重解析点及普通符号链接。"""
    for part in (path, *path.parents):
        if part.is_symlink():
            raise ValueError(f"禁止符号链接：{part}")
        if part.exists() and getattr(part.lstat(), "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
            raise ValueError(f"禁止重解析点：{part}")


def _absolute(path: str | Path) -> Path:
    result = Path(os.path.abspath(path))
    _no_links(result)
    return result


def _new_target(path: str | Path, sources: list[Path]) -> Path:
    target = _absolute(path)
    if target.exists():
        raise ValueError(f"目标已存在，必须指定新目录：{target}")
    if not target.parent.is_dir():
        raise ValueError("目标父目录必须已存在")
    for source in sources:
        if target == source or target.is_relative_to(source) or source.is_relative_to(target):
            raise ValueError("源与目标禁止嵌套，目标必须位于源范围之外")
    return target


def _relative(value: str) -> Path:
    if not isinstance(value, str) or not value or "\\" in value or ":" in value or "\x00" in value:
        raise ValueError("清单路径无效")
    pure = PurePosixPath(value)
    reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{index}" for index in range(1, 10)), *(f"LPT{index}" for index in range(1, 10))}
    if (pure.is_absolute() or not pure.parts or pure.as_posix() != value
            or any(part in {".", ".."} or part.rstrip(" .") != part
                   or part.split(".")[0].upper() in reserved or any(character in part for character in '<>"|?*')
                   for part in pure.parts)):
        raise ValueError(f"清单路径逃逸或不规范：{value}")
    return Path(*pure.parts)


def _json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"JSON清单不可读：{path.name}") from exc


def _write_json(path: Path, payload) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def _readonly(path: Path, *, offline: bool = False) -> sqlite3.Connection:
    # 已校验的离线副本不加载WAL，也不创建运行时旁路文件。
    db = sqlite3.connect(path.as_uri() + "?mode=ro" + ("&immutable=1" if offline else ""), uri=True, timeout=10)
    db.execute("PRAGMA query_only=ON")
    return db


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _table_columns(db: sqlite3.Connection, name: str) -> set[str]:
    return {row[1] for row in db.execute(f"PRAGMA table_info({_quote(name)})")}


def _check_database(db: sqlite3.Connection) -> None:
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("数据库完整性检查失败")
    if db.execute("PRAGMA foreign_key_check").fetchall():
        raise ValueError("数据库外键检查失败")


def _database_info(db: sqlite3.Connection) -> dict:
    schema = db.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name").fetchall()
    tables = {name: db.execute(f"SELECT COUNT(*) FROM {_quote(name)}").fetchone()[0]
              for kind, name, _, _ in schema if kind == "table" and not name.startswith("sqlite_")}
    return {
        "path": DATABASE_NAME,
        "tables": tables,
        "schema_version": db.execute("PRAGMA schema_version").fetchone()[0],
        "user_version": db.execute("PRAGMA user_version").fetchone()[0],
        "schema_sha256": hashlib.sha256(json.dumps(schema, ensure_ascii=False).encode("utf-8")).hexdigest(),
        "alembic_versions": [row[0] for row in db.execute("SELECT version_num FROM alembic_version ORDER BY version_num")]
        if "alembic_version" in tables else [],
    }


def _evidence_paths(value, pointer=None):
    pointer = [] if pointer is None else pointer
    if isinstance(value, dict):
        for key, item in value.items():
            if key in PATH_KEYS:
                if not isinstance(item, str) or not item:
                    raise ValueError("整改文件路径引用为空或无效")
                yield {"pointer": [*pointer, key], "original": item}
            elif isinstance(item, (dict, list)):
                yield from _evidence_paths(item, [*pointer, key])
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _evidence_paths(item, [*pointer, index])


def _raw_references(db: sqlite3.Connection) -> dict:
    result = {"contracts": [], "rectifications": []}
    columns = _table_columns(db, "contracts")
    if columns:
        if not {"id", "storage_path"} <= columns:
            raise ValueError("不支持的合同文件路径schema")
        status = "status" if "status" in columns else "''"
        for pk, raw, state in db.execute(f"SELECT id,storage_path,{status} FROM contracts ORDER BY id"):
            if not raw and state == "purged":
                continue
            if not isinstance(raw, str) or not raw:
                raise ValueError(f"合同文件引用缺失：{pk}")
            result["contracts"].append({"id": pk, "original": raw})
    columns = _table_columns(db, "rectifications")
    if "evidence_json" in columns:
        if "id" not in columns:
            raise ValueError("不支持的整改文件引用schema")
        contract_ids = {entry["id"] for entry in result["contracts"]}
        for pk, raw in db.execute("SELECT id,evidence_json FROM rectifications ORDER BY id"):
            try:
                evidence = json.loads(raw or "[]")
            except (ValueError, TypeError) as exc:
                raise ValueError(f"整改引用JSON无效：{pk}") from exc
            if not isinstance(evidence, list):
                raise ValueError(f"整改引用必须是材料列表：{pk}")
            ids = []
            for item in evidence:
                if not isinstance(item, dict):
                    raise ValueError(f"整改材料引用格式无效：{pk}")
                if "contract_id" in item:
                    cid = item["contract_id"]
                    if not isinstance(cid, int) or isinstance(cid, bool) or cid not in contract_ids:
                        raise ValueError(f"整改引用合同不存在或文件缺失：{pk}")
                    ids.append(cid)
                elif not list(_evidence_paths(item)):
                    raise ValueError(f"整改材料缺少可验证的文件引用：{pk}")
            result["rectifications"].append({"id": pk, "paths": list(_evidence_paths(evidence)), "contract_ids": ids})
    return result


def _secret(relative: Path) -> bool:
    for segment in relative.parts:
        name = segment.lower()
        if (name.startswith(".env") or name in {"keys", "secrets", ".ssh", "file_encrypt_key", "jwt_secret", "id_rsa", "id_ed25519"}
                or re.match(r"(?:keys?|secrets?|tokens?|credentials?|file_encrypt_key|jwt_secret)\.", name)
                or name.endswith((".key", ".pem", ".p12", ".pfx", ".key.json"))):
            return True
    return False


def _files(root: Path, exclusions: set[Path] | None = None) -> tuple[list[Path], list[str], list[str]]:
    included, excluded, folders = [], [], []

    def onerror(error):
        raise error  # 不允许os.walk静默忽略无法读取的目录。

    for current, directories, names in os.walk(root, followlinks=False, onerror=onerror):
        base = Path(current)
        _no_links(base)
        if base != root:
            folders.append(base.relative_to(root).as_posix())
        for name in list(directories):
            path = base / name
            _no_links(path)
            if _secret(path.relative_to(root)):
                directories.remove(name)
                excluded.append(path.relative_to(root).as_posix() + "/")
        for name in names:
            path = base / name
            _no_links(path)
            if not path.is_file():
                raise ValueError(f"存储目录包含非普通文件：{path.name}")
            if path in (exclusions or set()) or _secret(path.relative_to(root)):
                excluded.append(path.relative_to(root).as_posix())
            else:
                included.append(path)
    return sorted(included), sorted(excluded), sorted(folders)


def _storage_basis(storage: Path) -> dict:
    return {"flavor": "windows" if isinstance(storage, PureWindowsPath) else "posix", "path": storage.as_posix()}


def _basis_path(basis: dict):
    """只解释旧机器的路径语法，不查询旧机器的文件系统。"""
    if not isinstance(basis, dict) or basis.get("flavor") not in ("windows", "posix"):
        raise ValueError("源storage词法基准无效")
    raw = basis.get("path")
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise ValueError("源storage词法基准路径无效")
    pure = PureWindowsPath if basis["flavor"] == "windows" else PurePosixPath
    path = pure(raw)
    if not path.is_absolute() or ".." in path.parts or path.as_posix() != raw:
        raise ValueError("源storage词法基准必须是规范绝对路径")
    return path


def _lexical_reference(raw: str, basis: dict) -> str:
    """依据源路径类型计算唯一相对引用，兼容跨系统离线恢复。"""
    storage = _basis_path(basis)
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise ValueError("文件原始路径引用无效")
    pure = type(storage)
    value = pure(raw)
    if not value.is_absolute():
        if value.drive or value.root:
            raise ValueError("文件引用包含不明确的盘符或根路径")
        prefixed = value.parts and pure(value.parts[0]) == pure(storage.name)
        value = (storage.parent if prefixed else storage) / value
    normalizer = ntpath if isinstance(storage, PureWindowsPath) else posixpath
    value = pure(normalizer.normpath(str(value)))
    try:
        relative = value.relative_to(storage).as_posix()
    except ValueError as exc:
        raise ValueError(f"文件引用超出源storage基准范围：{raw}") from exc
    _relative(relative)
    return relative


def _resolve_reference(raw: str, storage: Path, inventory: set[Path]) -> str:
    relative = _lexical_reference(raw, _storage_basis(storage))
    path = _absolute(storage / _relative(relative))
    if path not in inventory:
        raise ValueError(f"文件引用不存在、缺失或属于排除项：{raw}")
    # Windows按不区分大小写的路径匹配；清单沿用实际收录文件的大小写。
    actual = next(candidate for candidate in inventory if candidate == path)
    return actual.relative_to(storage).as_posix()


def _references_with_paths(raw: dict, storage: Path, inventory: set[Path]) -> dict:
    for entry in raw["contracts"]:
        entry["relative"] = _resolve_reference(entry["original"], storage, inventory)
    for row in raw["rectifications"]:
        for entry in row["paths"]:
            entry["relative"] = _resolve_reference(entry["original"], storage, inventory)
    return raw


def _digest(path: Path) -> dict:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return {"size": path.stat().st_size, "sha256": digest.hexdigest()}


def _file_state(path: Path) -> tuple[int, int, int]:
    info = path.stat()
    return info.st_size, info.st_mtime_ns, info.st_ino


def _copy(source: Path, target: Path) -> None:
    _no_links(source)
    before = _file_state(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    with source.open("rb") as incoming, target.open("xb") as outgoing:
        shutil.copyfileobj(incoming, outgoing)
    if before != _file_state(source):
        raise ValueError("复制期间源文件已变化，请暂停写入后使用全新目标目录重试")


def _demo_identity(db: sqlite3.Connection, database: Path) -> dict | None:
    """只有库内及旁路双标记均已存在且匹配时才保留演示身份。"""
    marker = database.with_name(database.name + ".demo.json")
    has_table = bool(_table_columns(db, "demo_database_identity"))
    if not has_table or not marker.exists():
        return None
    _no_links(marker)
    identity = _json(marker)
    rows = db.execute("SELECT singleton,demo_id,kind,version FROM demo_database_identity").fetchall()
    if not isinstance(identity, dict) or len(rows) != 1:
        raise ValueError("演示库双标记无效")
    expected = {"kind": "a03-isolated-demo", "version": 1, "demo_id": rows[0][1], "database_name": database.name}
    try:
        uuid.UUID(expected["demo_id"])
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("演示库身份UUID无效") from exc
    if identity != expected or rows[0] != (1, expected["demo_id"], expected["kind"], 1):
        raise ValueError("演示库双标记不匹配")
    return expected


def snapshot(database: str | Path, storage: str | Path, target: str | Path) -> dict:
    """只读源库；预检成功后创建全新快照目录。失败后保留半成品供检查。"""
    database, storage = _absolute(database), _absolute(storage)
    if not database.is_file() or not storage.is_dir():
        raise ValueError("database必须是现有SQLite文件，storage必须是现有目录")
    target = _new_target(target, [database, storage])
    exclusions = {database, database.with_name(database.name + "-wal"), database.with_name(database.name + "-shm"), database.with_name(database.name + "-journal"),
                  database.with_name(database.name + ".demo.json")}
    files, excluded, folders = _files(storage, exclusions)
    for relative in [*(path.relative_to(storage).as_posix() for path in files), *folders]:
        _relative(relative)
    file_states = {path: _file_state(path) for path in files}
    with closing(_readonly(database)) as source:
        source.execute("BEGIN")
        _check_database(source)
        source_schema_version = source.execute("PRAGMA schema_version").fetchone()[0]
        references = _references_with_paths(_raw_references(source), storage, set(files))
        identity = _demo_identity(source, database)
        target.mkdir()
        (target / "storage").mkdir()
        for relative in folders:
            (target / "storage" / _relative(relative)).mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(target / DATABASE_NAME)) as destination:
            source.backup(destination)
            # 独立快照使用回滚日志模式，避免把WAL运行状态带入离线交付。
            destination.execute("PRAGMA journal_mode=DELETE")
            info = _database_info(destination)
    for path in files:
        _copy(path, target / "storage" / path.relative_to(storage))
    current_files, _, current_folders = _files(storage, exclusions)
    if current_files != files or current_folders != folders or any(_file_state(path) != file_states[path] for path in files):
        raise ValueError("快照期间storage发生变化，请暂停写入后使用全新目标目录重试")
    records = [{"path": DATABASE_NAME, **_digest(target / DATABASE_NAME)}]
    records.extend({"path": "storage/" + path.relative_to(storage).as_posix(),
                    **_digest(target / "storage" / path.relative_to(storage))} for path in files)
    manifest = {
        "format": "a03-demo-snapshot", "version": FORMAT_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "database": info, "files": records, "references": references,
        "source_storage": _storage_basis(storage),
        "directories": ["storage", *("storage/" + relative for relative in folders)],
        "source_sqlite_schema_version": source_schema_version,
        "excluded": excluded,
        "encryption": {"files_copied_verbatim": True, "keys_included": False,
                       "requires_original_controlled_key": True},
        "demo_identity": identity,
    }
    _write_json(target / MANIFEST_NAME, manifest)
    verify(target)
    return manifest


def _verified_references(db: sqlite3.Connection, manifest: dict, listed: set[str]) -> None:
    actual = _raw_references(db)
    saved = manifest.get("references")
    if not isinstance(saved, dict):
        raise ValueError("清单缺少数据库文件引用")
    basis = manifest.get("source_storage")
    pure = type(_basis_path(basis))
    try:
        plain = json.loads(json.dumps(saved))
        for entry in [*plain["contracts"], *(entry for row in plain["rectifications"] for entry in row["paths"])]:
            if not isinstance(entry, dict):
                raise ValueError("清单引用项必须是对象")
            relative = entry.pop("relative")
            _relative(relative)
            expected = _lexical_reference(entry["original"], basis)
            if pure(relative) != pure(expected):
                raise ValueError("原始文件引用与相对路径映射不一致")
            if "storage/" + relative not in listed:
                raise ValueError("文件引用未包含于完整清单")
        if plain != actual:
            raise ValueError("清单与数据库文件引用不一致")
    except (TypeError, KeyError) as exc:
        raise ValueError("清单引用结构无效") from exc


def verify(snapshot_path: str | Path) -> dict:
    """验证完整清单、路径、哈希及SQLite；不访问清单内的历史绝对路径。"""
    root = _absolute(snapshot_path)
    if not root.is_dir():
        raise ValueError("快照目录不存在")
    actual_files, excluded, actual_folders = _files(root)
    if excluded:
        raise ValueError("快照含密钥或配置排除项，清单无效")
    manifest = _json(root / MANIFEST_NAME)
    if not isinstance(manifest, dict) or manifest.get("format") != "a03-demo-snapshot" or manifest.get("version") != FORMAT_VERSION:
        raise ValueError("快照清单格式或版本无效")
    records = manifest.get("files")
    if not isinstance(records, list):
        raise ValueError("快照文件清单无效")
    directories = manifest.get("directories")
    if not isinstance(directories, list):
        raise ValueError("目录清单无效")
    for relative in directories:
        _relative(relative)
        if relative != "storage" and not relative.startswith("storage/"):
            raise ValueError("目录清单超出storage范围")
    if len(set(directories)) != len(directories) or set(directories) != set(actual_folders):
        raise ValueError("目录与清单不一致")
    listed = set()
    folded = set()
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("文件清单项无效")
        path = record.get("path")
        relative = _relative(path)
        if (path in listed or path.casefold() in folded or path == MANIFEST_NAME
                or (path != DATABASE_NAME and not path.startswith("storage/"))):
            raise ValueError("文件清单路径重复或超出快照范围")
        listed.add(path)
        folded.add(path.casefold())
        file = root / relative
        if not file.is_file():
            raise ValueError(f"清单文件缺失：{path}")
        if not isinstance(record.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", record["sha256"]):
            raise ValueError("清单SHA256无效")
        if _digest(file) != {"size": record.get("size"), "sha256": record["sha256"]}:
            raise ValueError(f"文件大小或哈希不匹配：{path}")
    actual = {path.relative_to(root).as_posix() for path in actual_files}
    if DATABASE_NAME not in listed or actual != listed | {MANIFEST_NAME}:
        raise ValueError("快照文件与清单不一致")
    if not (root / "storage").is_dir():
        raise ValueError("快照storage目录缺失")
    with closing(_readonly(root / DATABASE_NAME, offline=True)) as db:
        _check_database(db)
        if _database_info(db) != manifest.get("database"):
            raise ValueError("数据库schema版本或表行数与清单不一致")
        _verified_references(db, manifest, listed)
        identity = manifest.get("demo_identity")
        if identity is not None:
            if (not isinstance(identity, dict) or not isinstance(identity.get("demo_id"), str)
                    or not _table_columns(db, "demo_database_identity")):
                raise ValueError("演示身份清单无效")
            rows = db.execute("SELECT singleton,demo_id,kind,version FROM demo_database_identity").fetchall()
            if rows != [(1, identity.get("demo_id"), "a03-isolated-demo", 1)] or identity.get("kind") != "a03-isolated-demo" or identity.get("version") != 1:
                raise ValueError("演示身份清单与数据库不匹配")
            try:
                uuid.UUID(identity["demo_id"])
            except (ValueError, TypeError, KeyError) as exc:
                raise ValueError("演示身份UUID无效") from exc
    return manifest


def restore(snapshot_path: str | Path, target: str | Path) -> dict:
    """只恢复至新目录，合同及整改材料直接路径重定位；历史审计快照不变。"""
    root = _absolute(snapshot_path)
    target = _new_target(target, [root])
    manifest = verify(root)
    target.mkdir()
    storage = target / "storage"
    storage.mkdir()
    for relative in manifest["directories"]:
        (target / _relative(relative)).mkdir(parents=True, exist_ok=True)
    for record in manifest["files"]:
        relative = _relative(record["path"])
        _copy(root / relative, target / relative)
        if _digest(target / relative) != {"size": record["size"], "sha256": record["sha256"]}:
            raise ValueError("恢复复制期间快照发生变化，目标未验收")
    database = target / DATABASE_NAME
    with closing(sqlite3.connect(database)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        for entry in manifest["references"]["contracts"]:
            db.execute("UPDATE contracts SET storage_path=? WHERE id=?", (str(storage / _relative(entry["relative"])), entry["id"]))
        for row in manifest["references"]["rectifications"]:
            if not row["paths"]:
                continue
            raw = db.execute("SELECT evidence_json FROM rectifications WHERE id=?", (row["id"],)).fetchone()[0]
            evidence = json.loads(raw)
            for entry in row["paths"]:
                parent = evidence
                for key in entry["pointer"][:-1]:
                    parent = parent[key]
                parent[entry["pointer"][-1]] = str(storage / _relative(entry["relative"]))
            db.execute("UPDATE rectifications SET evidence_json=? WHERE id=?", (json.dumps(evidence, ensure_ascii=False), row["id"]))
        _check_database(db)
        if _database_info(db) != manifest["database"]:
            raise ValueError("恢复后的表行数或schema发生意外变化")
        db.commit()
    if manifest.get("demo_identity"):
        _write_json(database.with_name(database.name + ".demo.json"), {**manifest["demo_identity"], "database_name": DATABASE_NAME})
    return {"database": str(database), "storage": str(storage), "restored_to": str(target),
            "requires_original_controlled_key": True}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("snapshot", help="只读显式源库，写入新快照目录")
    create.add_argument("--database", required=True, help="现有SQLite文件（不读取.env）")
    create.add_argument("--storage", required=True, help="允许复制的完整存储目录")
    create.add_argument("--target", required=True, help="不存在的新目录，父目录必须已存在")
    check = commands.add_parser("verify", help="验证快照清单和SQLite完整性")
    check.add_argument("--snapshot", required=True)
    recover = commands.add_parser("restore", help="验证并恢复到新目录，禁止在线覆盖恢复")
    recover.add_argument("--snapshot", required=True)
    recover.add_argument("--target", required=True, help="不存在的新目录，父目录必须已存在")
    args = parser.parse_args(argv)
    try:
        if args.command == "snapshot":
            result = snapshot(args.database, args.storage, args.target)
        elif args.command == "verify":
            result = verify(args.snapshot)
        else:
            result = restore(args.snapshot, args.target)
    except (ValueError, OSError, sqlite3.Error) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
