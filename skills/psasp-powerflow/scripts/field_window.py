"""Time-bounded read-only capture worker for a verified PSASP window."""
import json
from pathlib import Path
import sys

from pfkit.common import check
from pfkit.desktop import desktop

if __name__ == "__main__":
    try:
        options = json.loads(sys.argv[2])
        action = options.pop("action")
        check(action in ("list_windows", "capture_view") and set(options) <= {"hwnd"},
              "只允许窗口读取")
        print(json.dumps(desktop(action, options, Path(sys.argv[1]))))
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
