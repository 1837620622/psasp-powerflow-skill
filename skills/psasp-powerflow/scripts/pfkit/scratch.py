"""Short-lived scratch space for a single child process, never the job's Temp."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
import warnings

from .common import _physical, check, workspace_root


def _remove_readonly_in(folder):
    """生成仅作用于 folder 内实体文件的只读解锁回调。"""
    def _unlock(func, path, _exc):
        target = Path(path)
        info = _physical(target)
        check(info is not None and target.resolve().is_relative_to(folder.resolve()), "拒绝清理越界或链接路径")
        os.chmod(target, stat.S_IWRITE | stat.S_IREAD)
        func(path)
    return _unlock


def _measure(folder, identity):
    """Reject replaced folders, links, other volumes and non-regular files."""
    pending = [folder]
    size = 0
    while pending:
        path = pending.pop()
        info = _physical(path)
        check(info, "临时路径发生变化")
        if path == folder:
            check(os.path.samestat(identity, info), "临时目录已被替换")
        if stat.S_ISDIR(info.st_mode):
            # overlayfs (Docker and similar containers) reports a different st_dev for
            # regular files than for their directory, so only directories are compared.
            check(info.st_dev == identity.st_dev, "临时路径发生变化")
            check(not os.path.ismount(path), "拒绝跨挂载点清理")
            pending.extend(path.iterdir())
        else:
            size += info.st_size
    return size


@contextmanager
def child_environment(parent, *, env=None, report=None):
    """Only a fresh directory owned by this call is eligible for removal."""
    root = workspace_root(parent, create=False)
    folder = Path(tempfile.mkdtemp(dir=root, prefix="scratch-"))
    identity = _physical(folder)
    child = dict(os.environ if env is None else env)
    child.update(TMP=str(folder), TEMP=str(folder), TMPDIR=str(folder), PYTHONDONTWRITEBYTECODE="1")
    try:
        yield child
    finally:
        try:
            size = _measure(folder, identity)
            current = _physical(folder)
            check(current and os.path.samestat(identity, current), "临时目录身份变化")
            handler = _remove_readonly_in(folder)
            if sys.version_info >= (3, 12):
                shutil.rmtree(folder, onexc=handler)
            else:
                shutil.rmtree(folder, onerror=handler)
        except (OSError, ValueError, RuntimeError) as exc:
            if report is not None:
                report.update(status="retained", directory=folder.name, reason=type(exc).__name__)
            warnings.warn(f"临时目录无法安全清理，请在本次运行目录检查 {folder.name}",
                          RuntimeWarning, stacklevel=2)
        else:
            if report is not None:
                report.update(status="removed", bytes_removed=size)
