#!/usr/bin/env python3
"""SubagentStart: give a subagent the work method's always-on rules and the tree
and finish rules (docs/rules-always.md).

`/work:forge` spawns agents that implement items, and the docs do not say
whether a SessionStart hook's context reaches them. Rules only — no board read,
so it is cheap. Silent where the project has no valid config. Fails open.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "lib"))


def main():
    try:
        from workitem import hookctx

        payload = hookctx.load_payload(sys.stdin)
        out = hookctx.emit("SubagentStart", hookctx.subagent_start(payload))
        if out:
            print(out)
    except Exception:  # noqa: BLE001 — a subagent must start regardless
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
