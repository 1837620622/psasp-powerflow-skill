"""Review a single exact solver request on a separate, interactive local console."""
import argparse
import json
import os
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

from pfkit import consent
from pfkit.common import check, load, unique
from pfkit.service import Service


def main(argv=None):
    cli = argparse.ArgumentParser(description="本机计算单次确认。不会启动求解器。")
    cli.add_argument("action", choices=consent.COMMANDS)
    cli.add_argument("path", nargs="?")
    cli.add_argument("--root", default=os.getenv("PSASP_WORKSPACE"))
    cli.add_argument("--other")
    cli.add_argument("--engine", choices=("matpower", "opendss", "powsybl"))
    cli.add_argument("--profile")
    opts = cli.add_mutually_exclusive_group()
    opts.add_argument("--options")
    opts.add_argument("--json")
    args = cli.parse_args(argv)
    try:
        check(args.root and Path(args.root).is_absolute(), "请通过 --root 指定绝对工作区路径")
        service = Service(args.root)
        options = (load(service.resolve(args.options)) if args.options else
                   json.loads(args.json or "{}", object_pairs_hook=unique))
        consent.approve(service, args.action, args.path, options=options, profile=args.profile,
                        other=args.other, engine=args.engine)
        return 0
    except (KeyboardInterrupt, EOFError):
        print("本机授权已取消", file=sys.stderr)
    except (ValueError, OSError, ImportError, RuntimeError, TypeError, KeyError) as exc:
        print(f"未授予本次计算许可。{exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
