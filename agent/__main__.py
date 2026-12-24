"""Command line: python3 -m agent --tickets <file> --api <url> --state <folder>"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from agent import llm
from agent.api import Api
from agent.runner import Runner
from agent.store import StateLocked, Store
from agent.understand import DEFAULT_VARIANT, VARIANTS


def main() -> int:
    parser = argparse.ArgumentParser(prog="run.sh")
    parser.add_argument("--tickets", type=Path, required=True)
    parser.add_argument("--api", required=True)
    parser.add_argument("--state", type=Path, required=True)
    options = parser.parse_args()
    variant = os.environ.get("AGENT_PROMPT", DEFAULT_VARIANT)
    if variant not in VARIANTS:
        parser.error(f"AGENT_PROMPT must be one of {sorted(VARIANTS)}")

    tickets = json.loads(options.tickets.read_text(encoding="utf-8"))
    try:
        store = Store(options.state)
    except StateLocked as e:
        print(e, file=sys.stderr)
        return 3
    if all(store.is_done(t["ticket_id"]) for t in tickets):
        print("nothing to do")
        return 0
    model = llm.from_env()
    try:
        model.check()
    except llm.ModelUnavailable as e:
        print(e, file=sys.stderr)
        return 2
    failed = Runner(Api(options.api), store, model, variant).run(tickets)
    if failed:
        print(f"{failed} ticket(s) not finished. Run the same command again to continue.", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
