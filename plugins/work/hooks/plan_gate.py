#!/usr/bin/env python3
"""PreToolUse: the work plugin's plan gate (see workitem/gates.py).

Fails open: the decision is JSON on stdout with exit 0, and any error means
silence, so the tool call goes ahead.
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "lib"))


def main():
    try:
        from workitem import gates, hookctx

        decision = gates.plan_decision(hookctx.load_payload(sys.stdin))
        if decision:
            print(json.dumps(decision))
    except Exception:  # noqa: BLE001 — a gate never breaks a turn
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
