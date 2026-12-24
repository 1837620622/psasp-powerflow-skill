"""Optional local Codex Bash hook. Catch visible approval commands, never run them."""
import json
import sys

# Interactive launchers can ask for confirmation without invoking approve.py.
_REVIEW_ONLY = ("approve.py", "windows_test.py", "02-test.cmd", "check_powsybl.py",
                "consent.approve", ".psasp-powerflow-consent")
_MAX_BYTES = 1024 * 1024


def main():
    try:
        raw = sys.stdin.buffer.read(_MAX_BYTES + 1)
        if len(raw) <= _MAX_BYTES:
            event = json.loads(raw.decode("utf-8"))
            command = event["tool_input"]["command"]
            if (event["hook_event_name"] == "PreToolUse" and event["tool_name"] == "Bash"
                    and isinstance(command, str) and command.strip()):
                text = command.casefold()
                if not any(marker in text for marker in _REVIEW_ONLY):
                    return 0
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass
    # Do not echo customer paths, shell arguments or malformed data into the chat.
    print("Command denied. Check the hook input. Only a human may approve a solver run.", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
