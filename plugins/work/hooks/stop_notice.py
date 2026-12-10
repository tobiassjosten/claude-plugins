#!/usr/bin/env python3
"""Stop: notice a dirty main checkout (see workitem/hookctx.stop_notice).

The edit gate cannot see writes made through Bash (`sed -i`, a redirect, a
heredoc, `git apply`), so a main checkout can end up dirty with no gate firing,
and those changes then sit in no tree: a tree created from origin/<default>
will not contain them, and shipping a tree will not carry them. This
says so at the end of a turn, as a systemMessage, in a main-checkout session
only.

Never blocks and fails open: any error means no output and exit 0.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "lib"))


def main():
    try:
        from workitem import hookctx

        out = hookctx.system_message(hookctx.stop_notice(hookctx.load_payload(sys.stdin)))
        if out:
            print(out)
    except Exception:  # noqa: BLE001 — a notice never stops a turn
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
