#!/usr/bin/env python3
"""SessionStart (startup, resume, clear, compact): inject the methods the
repository declares in .claude/code-methods.json, and report in one line what
is wrong with the declaration. See lib/codemethods/inject.py.

Fails open: whatever goes wrong, the session starts.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "lib"))


def main():
    try:
        from codemethods import inject

        payload = inject.load_payload(sys.stdin)
        text = inject.context(inject.project_root(payload), report=True)
        event = payload.get("hook_event_name")
        out = inject.emit(event if isinstance(event, str) and event else "SessionStart", text)
        if out:
            print(out)
    except Exception:  # noqa: BLE001 — a session must start regardless
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
