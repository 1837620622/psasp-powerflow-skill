"""PSASP Powerflow CLI. Paths are relative to --root."""
import argparse
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
if __name__ == "__main__":
    sys.dont_write_bytecode = True

from pfkit import AUTHOR, VERSION
from pfkit.common import load, unique
from pfkit.service import ACTIONS, Service


def main(argv=None):
    cli = argparse.ArgumentParser(description=f"PSASP Powerflow · {AUTHOR}")
    cli.add_argument("action", choices=ACTIONS)
    cli.add_argument("path", nargs="?", help="relative path under --root")
    cli.add_argument("--root", default=os.environ.get("PSASP_WORKSPACE") or Path.home() / "PSASP-Work")
    cli.add_argument("--profile", help="explicit native calibration JSON file")
    cli.add_argument("--other", help="second path for audit/diff")
    cli.add_argument("--engine", choices=("matpower", "opendss", "powsybl"))
    cli.add_argument("--confirm", action="store_true", help="request this operation after local confirmation")
    cli.add_argument("--version", action="version", version=VERSION)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--options", help="options JSON file relative to root")
    group.add_argument("--max-age-hours", type=float, help="read-only archive age for temp or diagnose")
    group.add_argument("--request", help="original task description for route, or - for stdin")
    group.add_argument("--json", help="inline options JSON")
    args = cli.parse_args(argv)
    try:
        service = Service(args.root)
        if args.request is not None:
            if args.action != "route":
                raise ValueError("--request 仅用于 route")
            opt = {"request": sys.stdin.read(12001) if args.request == "-" else args.request}
        elif args.max_age_hours is not None:
            if args.action not in ("temp", "diagnose"):
                raise ValueError("--max-age-hours 仅用于 temp 和 diagnose")
            opt = {"max_age_hours": args.max_age_hours}
        elif args.options is not None:
            opt = load(service.resolve(args.options))
        elif args.json is not None:
            opt = json.loads(args.json, object_pairs_hook=unique)
        else:
            opt = {}
        answer = service.call(args.action, args.path, options=opt, profile=args.profile,
                              other=args.other, engine=args.engine, confirm=args.confirm)
        print(json.dumps(answer, ensure_ascii=False, allow_nan=False, indent=2))
        return 2 if answer.get("ok") is False else 0
    except Exception as exc:
        print(json.dumps({"error": str(exc), "type": type(exc).__name__},
                         ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
