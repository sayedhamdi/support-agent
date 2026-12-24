"""Command line: python3 -m agent --tickets <file> --api <url> --state <folder>"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from agent import llm
from agent.api import Api
from agent.runner import Runner
from agent.store import StateLocked, Store
from agent.understand import DEFAULT_VARIANT, VARIANTS


def code_version() -> str:
    git = ["git", "-C", str(Path(__file__).resolve().parent)]
    try:
        commit = subprocess.run(git + ["rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        changed = subprocess.run(git + ["status", "--porcelain", "-uno"], capture_output=True, text=True, check=True).stdout
        return commit + ("+changes" if changed else "")
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def main() -> int:
    parser = argparse.ArgumentParser(prog="run.sh")
    parser.add_argument("--tickets", type=Path, required=True)
    parser.add_argument("--api", required=True)
    parser.add_argument("--state", type=Path, required=True)
    options = parser.parse_args()
    variant = os.environ.get("AGENT_PROMPT", DEFAULT_VARIANT)
    if variant not in VARIANTS:
        parser.error(f"AGENT_PROMPT must be one of {sorted(VARIANTS)}")

    try:
        tickets = json.loads(options.tickets.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        parser.error(f"cannot read {options.tickets}: {e}")
    if not isinstance(tickets, list):
        parser.error(f"{options.tickets} must contain a list of tickets")
    usable = [t for t in tickets if isinstance(t, dict) and isinstance(t.get("ticket_id"), str) and t["ticket_id"]]
    if len(usable) < len(tickets):  # without an id the API accepts no reply either
        print(f"{len(tickets) - len(usable)} ticket(s) without a ticket_id cannot be answered", file=sys.stderr)
    try:
        store = Store(options.state)
    except StateLocked as e:
        print(e, file=sys.stderr)
        return 3
    if all(store.is_done(t["ticket_id"]) for t in usable):
        print("nothing to do")
        return 0
    model = llm.from_env()
    try:
        model.check()
    except llm.ModelUnavailable as e:
        print(e, file=sys.stderr)
        return 2
    store.describe_run({"code": code_version(), "model": model.model, "digest": model.digest(), "prompt": variant})
    failed = Runner(Api(options.api), store, model, variant).run(usable)
    if failed:
        print(f"{failed} ticket(s) not finished. Run the same command again to continue.", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
