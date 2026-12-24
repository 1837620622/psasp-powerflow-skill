"""One approved PowSyBl request on stdin. Never accept a command or import path."""
from __future__ import annotations

import json
from pathlib import Path
import sys


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from pfkit import powsybl
    from pfkit.common import check, inside, number, unique, workspace_root

    raw = sys.stdin.buffer.read(1_000_001)
    check(len(raw) <= 1_000_000, "PowSyBl 子进程请求过大")
    request = json.loads(raw, object_pairs_hook=unique, parse_constant=number)
    check(isinstance(request, dict) and set(request) == {"root", "path", "run", "options"},
          "PowSyBl 子进程请求格式无效")
    root = workspace_root(request["root"], create=False)
    dest = inside(root, request["run"])
    check(dest.parent == root / "runs" and dest.name.startswith("bridge-"), "无效的运行目录")
    src = inside(root, request["path"]) if request["path"] is not None else None
    powsybl.run(src, dest, request["options"])


if __name__ == "__main__":
    main()
