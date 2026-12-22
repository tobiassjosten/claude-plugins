#!/usr/bin/env python3
"""SubagentStart: give every subagent the methods the repository declares,
since what SessionStart injected does not reach it. Problems with the
declaration are reported at session start only. See lib/codemethods/inject.py.

Fails open: whatever goes wrong, the subagent starts.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "lib"))


def main():
    try:
        from codemethods import inject

        payload = inject.load_payload(sys.stdin)
        text = inject.context(inject.project_root(payload), report=False)
        out = inject.emit("SubagentStart", text)
        if out:
            print(out)
    except Exception:  # noqa: BLE001 — a subagent must start regardless
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
