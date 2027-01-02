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


_SAFE_ENV_KEYS = frozenset({
    "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "OS",
    "USERPROFILE", "USERNAME", "USERDOMAIN", "USERDOMAIN_ROAMINGPROFILE",
    "HOMEDRIVE", "HOMEPATH", "HOME",
    "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "PROGRAMDATA",
    "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432",
    "LOCALAPPDATA", "APPDATA", "PUBLIC", "ALLUSERSPROFILE",
    "TEMP", "TMP", "TMPDIR", "PATH", "PATHEXT",
    "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER",
    "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TERM",
    "SYSTEM", "USER", "PROGRAM",
    "PYTHONDONTWRITEBYTECODE", "PYTHONUTF8", "PYTHONIOENCODING",
})
_SENSITIVE_ENV_PARTS = (
    "API_KEY", "TOKEN", "SECRET", "PASSWORD", "PASSWD", "CREDENTIAL", "COOKIE", "AUTH",
    "ACCESS_KEY", "PRIVATE", "PROXY", "DATABASE_URL", "SIGNING", "BEARER",
)
_DANGEROUS_ENV = frozenset({
    "PYTHONPATH", "PYTHONHOME", "PYTHONSTARTUP", "PYTHONEXECUTABLE",
    "PYTHONUSERBASE", "PYTHONINSPECT", "PYTHONBREAKPOINT", "PYTHONCASEOK",
    "PYTHONOPTIMIZE", "PYTHONWARNINGS",
    # 动态加载器钩子：避免子进程被注入任意库或劫持库搜索路径
    "LD_PRELOAD", "LD_LIBRARY_PATH", "LD_AUDIT",
    "DYLD_INSERT_LIBRARIES", "DYLD_LIBRARY_PATH", "DYLD_FRAMEWORK_PATH",
})


def _sanitize_env(source=None) -> dict[str, str]:
    """剔除敏感凭据、动态加载器钩子与危险 Python 环境变量，保留 PSASP 与系统运行必需项。"""
    raw = os.environ if source is None else source
    clean: dict[str, str] = {}
    for key, val in raw.items():
        if not isinstance(key, str) or not isinstance(val, str):
            continue
        up = key.upper()
        if any(part in up for part in _SENSITIVE_ENV_PARTS):
            continue
        if up.startswith("PSASP_"):
            clean[key] = val
            continue
        if up in _DANGEROUS_ENV:
            continue
        if up in _SAFE_ENV_KEYS:
            clean[key] = val
            continue
        if up.startswith("PYTHON"):
            continue
        clean[key] = val
    return clean


@contextmanager
def child_environment(parent, *, env=None, report=None):
    """Only a fresh directory owned by this call is eligible for removal."""
    root = workspace_root(parent, create=False)
    folder = Path(tempfile.mkdtemp(dir=root, prefix="scratch-"))
    identity = _physical(folder)
    child = _sanitize_env(os.environ if env is None else env)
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
