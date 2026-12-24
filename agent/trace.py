"""Shows what happened to a ticket: python3 -m agent.trace --state <folder> [ticket] [--full]"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from agent.store import Store


def short(event: dict) -> str:
    d, step = event["data"], event["step"]
    if step == "ticket":
        return f"{d.get('customer_id')}: {d.get('text')}"
    if step in ("sending", "asking"):
        return f"INTERRUPTED, no answer recorded: {d.get('path') or d.get('purpose')} {d.get('key') or ''}"
    if step == "understood":
        return f"language {d['language']}, requests: {', '.join(d['requests'])}"
    if step == "model":
        size = f"{d.get('tokens_in')} tokens in, {d.get('tokens_out')} out, waited {d.get('waited_ms', 0) / 1000:.1f}s"
        return f"{d['purpose']} ({d['model']}, {size})\n{d['raw']}"
    if step == "safety":
        return f"model says danger: {d['model']}, keywords: {d['keywords'] or 'none'}"
    if step == "api":
        key = f"  key={d['key']}" if d["key"] else ""
        return f"{d['method']} {d['path']}  attempt {d['attempt']}: {d['problem'] or d['status']}{key}"
    if step == "decision":
        writes = ", ".join(d["actions"]) or "no write"
        return f"{d['request']} -> {d['status']} by {d['rule']} ({writes})\nfacts: {json.dumps(d['facts'], ensure_ascii=False)}"
    if step == "plan":
        body = d[-1]["body"]
        return f"{len(d)} write(s) saved before sending: {', '.join(a['key'] for a in d)}\nreply [{body['status']}] {body['text']}"
    return json.dumps(d, ensure_ascii=False) if d else ""


def main() -> None:
    parser = argparse.ArgumentParser(prog="trace.sh")
    parser.add_argument("ticket", nargs="?", help="ticket id; leave out to list the tickets")
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--full", action="store_true", help="print every event as JSON, prompts included")
    options = parser.parse_args()
    if not (options.state / "agent.db").exists():
        parser.error(f"no state in {options.state}")
    store = Store(options.state, exclusive=False)  # can be used while the agent runs
    if not options.ticket:
        for tid in store.ticket_ids():
            print(tid, "done" if store.is_done(tid) else "unfinished")
        return
    events = store.events(options.ticket)
    if not events:
        parser.error(f"no events for {options.ticket}")
    run = None
    for e, following in zip(events, events[1:] + [None]):
        if e["run_id"] != run:
            run = e["run_id"]
            print(f"--- run started {time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(float(run)))}  "
                  + "  ".join(f"{k}={v}" for k, v in store.about_run(run).items()))
        if options.full:
            print(json.dumps({k: e[k] for k in ("at", "step", "ms", "data")}, ensure_ascii=False))
            continue
        if e["step"] in ("sending", "asking") and following and following["step"] in ("api", "model"):
            continue  # the answer is on the next line
        took = f"{e['ms'] / 1000:6.2f}s" if e["ms"] is not None else " " * 7
        print(f"{took}  {e['step']:<12} " + short(e).replace("\n", "\n" + " " * 22))


if __name__ == "__main__":
    main()
