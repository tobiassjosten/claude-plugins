#!/usr/bin/env python3
"""SessionStart (startup, resume, clear, compact): inject the work method, and
record the plugin's bin/ for a status line (hookctx.record_bin).

Fails open: whatever goes wrong, the session starts. What it never does
silently is fail to read the board or this tree's task marker — see
workitem/hookctx.py.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "lib"))


def main():
    try:
        from workitem import hookctx

        payload = hookctx.load_payload(sys.stdin)
        hookctx.record_bin()
        out = hookctx.emit(payload.get("hook_event_name") or "SessionStart", hookctx.session_start(payload))
        if out:
            print(out)
    except Exception:  # noqa: BLE001 — a session must start regardless
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
