"""Create and verify a private SQLite snapshot without copying a live DB file."""
from __future__ import annotations

import argparse
import os
import sqlite3
import shutil
import zipfile
import tempfile
from pathlib import Path


def check_database(path: Path) -> tuple[int, int]:
    if not path.is_file():
        raise FileNotFoundError(f"数据库不存在：{path}")
    with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        result = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise RuntimeError(f"SQLite 完整性检查失败：{result}")
        foreign_keys = conn.execute("PRAGMA foreign_key_check").fetchall()
        if foreign_keys:
            raise RuntimeError(f"SQLite 外键检查失败：{len(foreign_keys)} 处")
        version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        conversations = conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
        return version, conversations


def backup_database(source: Path, destination: Path) -> tuple[int, int]:
    if not source.is_file():
        raise FileNotFoundError(f"源数据库不存在：{source}")
    if destination.exists():
        raise FileExistsError(f"备份文件已存在：{destination}")
    with sqlite3.connect(source) as check:
        tables = {row[0] for row in check.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "image_attachments" in tables and check.execute("SELECT 1 FROM image_attachments LIMIT 1").fetchone():
            raise RuntimeError("数据库含图片附件，请使用 backup_bundle 同时备份图片目录。")
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(descriptor)
    try:
        with sqlite3.connect(source) as original, sqlite3.connect(destination) as backup:
            original.backup(backup)
        return check_database(destination)
    except Exception:
        destination.unlink(missing_ok=True)
        raise


def restore_database(source: Path, destination: Path) -> tuple[int, int]:
    if not source.is_file():
        raise FileNotFoundError(f"备份文件不存在：{source}")
    if destination.exists():
        raise FileExistsError(f"目标数据库已存在：{destination}")
    check_database(source)
    with sqlite3.connect(source) as check:
        tables = {row[0] for row in check.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "image_attachments" in tables and check.execute("SELECT 1 FROM image_attachments LIMIT 1").fetchone():
            raise RuntimeError("备份含图片附件，请使用 restore_bundle 同时恢复图片目录。")
    return backup_database(source, destination)


def backup_bundle(source_db: Path, image_dir: Path, destination: Path) -> tuple[int, int]:
    """Bundle a consistent SQLite snapshot with every referenced image."""
    if destination.exists():
        raise FileExistsError(destination)
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix="image-backup-") as directory:
        snapshot = Path(directory) / "database.sqlite3"
        if not source_db.is_file():
            raise FileNotFoundError(source_db)
        with sqlite3.connect(source_db) as original, sqlite3.connect(snapshot) as backup:
            original.backup(backup)
        result = check_database(snapshot)
        with sqlite3.connect(snapshot) as conn:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            files = [(row[0], row[1]) for row in conn.execute("SELECT file_name, byte_size FROM image_attachments")] if "image_attachments" in tables else []
        missing = [name for name, size in files if not (image_dir / name).is_file() or (image_dir / name).stat().st_size != size]
        if missing:
            raise FileNotFoundError(f"备份缺少 {len(missing)} 张图片。")
        descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(descriptor, "wb") as handle, zipfile.ZipFile(handle, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.write(snapshot, "database.sqlite3")
                for name, _ in files:
                    archive.write(image_dir / name, "images/" + name)
        except Exception:
            destination.unlink(missing_ok=True)
            raise
    return result


def restore_bundle(source: Path, destination_db: Path, image_dir: Path) -> tuple[int, int]:
    if destination_db.exists() or image_dir.exists():
        raise FileExistsError("目标数据库或图片目录已存在。")
    with tempfile.TemporaryDirectory(prefix="image-restore-") as directory:
        root = Path(directory)
        with zipfile.ZipFile(source) as archive:
            names = archive.namelist()
            if any(name not in {"database.sqlite3"} and not (name.startswith("images/") and
                    len(Path(name).parts) == 2 and Path(name).name.endswith(".jpg")) for name in names):
                raise ValueError("备份包含非法路径。")
            archive.extractall(root)
        snapshot = root / "database.sqlite3"
        result = check_database(snapshot)
        with sqlite3.connect(snapshot) as conn:
            files = [(row[0], row[1]) for row in conn.execute("SELECT file_name, byte_size FROM image_attachments")]
        if any(Path(name).name != name or not (root / "images" / name).is_file()
               or (root / "images" / name).stat().st_size != size for name, size in files):
            raise ValueError("备份图片与数据库不一致。")
        destination_db.parent.mkdir(parents=True, exist_ok=True)
        image_dir.mkdir(parents=True, exist_ok=False)
        try:
            shutil.copy2(snapshot, destination_db)
            for name, _ in files:
                shutil.copy2(root / "images" / name, image_dir / name)
        except Exception:
            destination_db.unlink(missing_ok=True)
            shutil.rmtree(image_dir, ignore_errors=True)
            raise
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="SQLite 备份与隔离恢复验收")
    parser.add_argument("operation", choices=("backup", "restore", "check", "bundle-backup", "bundle-restore"))
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path, nargs="?")
    parser.add_argument("--image-dir", type=Path)
    args = parser.parse_args()
    if args.operation == "check":
        result = check_database(args.source)
    elif args.operation in {"bundle-backup", "bundle-restore"}:
        if args.destination is None or args.image_dir is None:
            parser.error("bundle-backup/bundle-restore 需要目标路径和 --image-dir")
        result = (backup_bundle(args.source, args.image_dir, args.destination)
                  if args.operation == "bundle-backup"
                  else restore_bundle(args.source, args.destination, args.image_dir))
    else:
        if args.destination is None:
            parser.error("backup/restore 需要目标路径")
        result = (backup_database if args.operation == "backup" else restore_database)(args.source, args.destination)
    print(f"检查通过：schema v{result[0]}，会话 {result[1]} 条")


if __name__ == "__main__":
    main()
