"""Dispatch one registered FastMCP tool locally and exit without a server subprocess."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

from pfkit.common import check, number, unique


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tool")
    parser.add_argument("--root", default=os.getenv("PSASP_WORKSPACE") or Path.home() / "PSASP-Work")
    parser.add_argument("--json", default="{}")
    args = parser.parse_args()
    try:
        check(Path(args.root).is_absolute(), "请提供绝对工作区路径")
        values = json.loads(args.json, object_pairs_hook=unique, parse_constant=number)
        check(isinstance(values, dict), "参数必须是 JSON 对象")
        from mcp_server import server
        app = server(args.root, only=args.tool)
        response = asyncio.run(app.call_tool(args.tool, values))
        if isinstance(response, tuple):
            result = response[1]
        else:
            # Images are native MCP content blocks. No conversion or drawing.
            result = {"content": [item.model_dump(mode="json", exclude_none=True) for item in response]}
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 2 if result.get("ok") is False else 0
    except Exception as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
