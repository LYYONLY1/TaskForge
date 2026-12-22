"""Guard existing links in a trusted, single-user workspace before opening mutable files."""

import stat
from pathlib import Path


def check_local(path: Path, *, directory=False):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    reparse = getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    if stat.S_ISLNK(info.st_mode) or reparse or (not directory and info.st_nlink > 1):
        raise ValueError(f"拒绝使用链接或重解析点 {path.name}。")
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(info.st_mode):
        raise ValueError(f"运行路径类型不符 {path.name}。")


def check_folder(folder):
    # Include var/ for the CLI's relative paths. Absolute roots are chosen by the caller.
    if not folder.is_absolute():
        for parent in reversed(folder.parents):
            check_local(parent, directory=True)
    check_local(folder, directory=True)


def check_database(path):
    for suffix in ("", "-journal", "-wal", "-shm"):
        check_local(path.with_name(path.name + suffix))


def check_run(folder):
    check_folder(folder.parent)
    check_local(folder, directory=True)
    check_local(folder / "run.lock")
    for name in ("state", "loop", "plan", "lease", "agent"):
        check_database(folder / f"{name}.sqlite")
