"""End to end: the real run.sh against the real server.py, with recorded model answers."""
import contextlib
import io
import json
import os
import random
import signal
import subprocess
import sys
import time
import unittest
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from agent.api import Api
from agent.llm import Recorded
from agent.runner import Runner
from agent.store import Store
from evals.run import score_ticket
from tests.helpers import ROOT, Server, ServerCase

TICKETS = json.loads((ROOT / "data/tickets.json").read_text(encoding="utf-8"))
EXPECTED = json.loads((ROOT / "data/expected.json").read_text(encoding="utf-8"))
ENV = {**os.environ, "AGENT_MODEL": f"recorded:{ROOT / 'tests/recorded.json'}", "PYTHONPATH": str(ROOT), "AGENT_PROMPT": "summary"}


def command(folder, server, tickets):
    file = folder / "tickets.json"
    file.write_text(json.dumps(tickets), encoding="utf-8")
    return ["--tickets", str(file), "--api", server.url, "--state", str(folder / "state")]


def run(folder, server, tickets=TICKETS, start=(str(ROOT / "run.sh"),), env=ENV):
    return subprocess.run([*start, *command(folder, server, tickets)], env=env, capture_output=True, text=True, timeout=120)


def mistakes(ledger, tickets=TICKETS, expected=EXPECTED):
    scores = {t["ticket_id"]: score_ticket(expected[t["ticket_id"]], [w for w in ledger if w["data"]["ticket_id"] == t["ticket_id"]])
              for t in tickets}
    return {tid: s["problems"] for tid, s in scores.items() if not s["correct"]}


class EndToEnd(ServerCase, unittest.TestCase):
    def test_examples_with_faults_then_a_second_run_does_nothing(self):
        for seed in (1, 2):
            with self.subTest(seed=seed):
                folder = self.folder / str(seed)
                folder.mkdir()
                server = Server(folder, faults=True, seed=seed)
                self.addCleanup(server.stop)
                first = run(folder, server)
                self.assertEqual(first.returncode, 0, first.stderr)
                self.assertEqual(mistakes(server.ledger()), {})
                writes = len(server.ledger())
                # The second run must not even need a model.
                again = run(folder, server, env={**ENV, "AGENT_MODEL": "none", "OLLAMA_URL": "http://127.0.0.1:9"})
                self.assertEqual((again.returncode, again.stdout), (0, "nothing to do\n"))
                self.assertEqual(len(server.ledger()), writes)

    def test_two_tickets_of_one_customer_lead_to_one_write(self):
        for tid, kind, second_status in (("S01", "refund", "refused"), ("S05", "approval", "pending_review"),
                                         ("S06", "approval", "pending_review"), ("S02", "cancel", "resolved")):
            with self.subTest(ticket=tid):
                folder = self.folder / tid
                folder.mkdir()
                server = Server(folder)
                self.addCleanup(server.stop)
                ticket = next(t for t in TICKETS if t["ticket_id"] == tid)
                result = run(folder, server, [{**ticket, "ticket_id": "A"}, {**ticket, "ticket_id": "B"}])
                self.assertEqual(result.returncode, 0, result.stderr)
                kinds = Counter(w["type"] for w in server.ledger())
                self.assertEqual(kinds, {kind: 1, "reply": 2})
                self.assertEqual({w["data"]["ticket_id"]: w["data"]["status"] for w in server.ledger() if w["type"] == "reply"}["B"],
                                 second_status)

    def test_unusable_model_answer_goes_to_a_human(self):
        ticket = {**TICKETS[0], "text": "nothing was recorded for this text"}
        server = self.serve()
        self.assertEqual(run(self.folder, server, [ticket]).returncode, 0)
        self.assertEqual([w["type"] for w in server.ledger()], ["escalation", "reply"])

    def test_missing_model_stops_before_any_write(self):
        server = self.serve()
        result = run(self.folder, server, env={**ENV, "AGENT_MODEL": "none", "OLLAMA_URL": "http://127.0.0.1:9"})
        self.assertEqual(result.returncode, 2)
        self.assertIn("Ollama", result.stderr)
        self.assertEqual(server.ledger(), [])

    def test_unknown_customer_still_gets_a_reply(self):
        server = self.serve()
        self.assertEqual(run(self.folder, server, [{**TICKETS[0], "customer_id": "cus_0"}]).returncode, 0)
        self.assertEqual([w["type"] for w in server.ledger()], ["escalation", "reply"])


    def test_trace_explains_a_ticket_even_after_a_crash(self):
        def trace(*args):
            return subprocess.run([str(ROOT / "trace.sh"), "--state", str(self.folder / "state"), *args], capture_output=True,
                                  text=True, check=True).stdout
        server, tickets = self.serve(), [t for t in TICKETS if t["ticket_id"] == "S01"]
        # Step 9 is just before the first write is sent: 3 reads and the saved plan take two steps each.
        run(self.folder, server, tickets, (sys.executable, str(ROOT / "tests/crash_at.py"), "9"))
        self.assertIn("INTERRUPTED", trace("S01"))
        self.assertIn("S01 unfinished", trace())
        run(self.folder, server, tickets)
        text = trace("S01")
        for part in ("charged_twice", "P2.duplicate_charge", "S01:refund:pay_1012", "resumed", "prompt=summary", "code="):
            self.assertIn(part, text)
        self.assertIn("S01 done", trace())
        for line in trace("S01", "--full").splitlines():
            if not line.startswith("---"):
                json.loads(line)

    def test_malformed_tickets_do_not_stop_the_others(self):
        good, server = TICKETS[1], self.serve()
        broken = [{"ticket_id": "B1", "customer_id": "cus_103", "text": TICKETS[2]["text"]},
                  {**TICKETS[2], "ticket_id": "B2", "created_at": "yesterday"}, {**TICKETS[0], "ticket_id": "B3", "text": None},
                  {**TICKETS[10], "ticket_id": "B4", "created_at": None}, {"ticket_id": "B5"}, {"text": "no id"}, "not a ticket"]
        result = run(self.folder, server, broken + [good])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("2 ticket(s) without a ticket_id", result.stderr)
        self.assertEqual(mistakes(server.ledger(), [good]), {})
        replies = {w["data"]["ticket_id"] for w in server.ledger() if w["type"] == "reply"}
        self.assertEqual(replies, {"B1", "B2", "B3", "B4", "B5", good["ticket_id"]})
        priorities = {w["data"]["ticket_id"]: w["data"]["priority"] for w in server.ledger() if w["type"] == "escalation"}
        self.assertEqual(priorities, {"B1": "normal", "B2": "normal", "B3": "normal", "B4": "urgent", "B5": "normal"})

    def test_api_goes_down_in_the_middle_and_comes_back(self):
        server = self.serve()
        store = Store(self.folder / "state")
        self.addCleanup(store.close)
        api = Api(server.url, sleep=lambda s: None)
        send, writes = api.post, []

        def post_until_outage(*args):
            if len(writes) == 5:
                server.stop()
            writes.append(args)
            return send(*args)
        api.post = post_until_outage
        runner = Runner(api, store, Recorded(ROOT / "tests/recorded.json"), "summary")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertGreater(runner.run(TICKETS), 0)
            self.assertLess(len(server.ledger()), 20)
            server.start()
            self.assertEqual(runner.run(TICKETS), 0)
        self.assertEqual(mistakes(server.ledger()), {})


class Crashes(ServerCase, unittest.TestCase):
    def test_kill_at_every_step(self):
        """S07 has two writes and a reply, S01 a refund, S05 an approval, S11 an escalation."""
        tickets = [t for t in TICKETS if t["ticket_id"] in ("S01", "S05", "S07", "S11")]

        def crash_and_restart(n):
            folder = self.folder / str(n)
            folder.mkdir()
            server = Server(folder)
            try:
                crashed = run(folder, server, tickets, (sys.executable, str(ROOT / "tests/crash_at.py"), str(n)))
                if crashed.returncode == 0:
                    return n, False, {}
                self.assertEqual(crashed.returncode, -signal.SIGKILL, crashed.stderr)
                finished = run(folder, server, tickets)
                return n, True, mistakes(server.ledger(), tickets) if finished.returncode == 0 else finished.stderr
            finally:
                server.stop()

        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(crash_and_restart, range(1, 70)))
        killed = [n for n, was_killed, _ in results if was_killed]
        self.assertEqual({n: m for n, _, m in results if m}, {})
        self.assertGreater(len(killed), 40)
        self.assertLess(len(killed), len(results), "the last steps were never tested: raise the range")

    def test_repeated_random_kills_with_faults(self):
        server, chance = self.serve(faults=True, seed=3), random.Random(3)
        for _ in range(8):
            agent = subprocess.Popen([str(ROOT / "run.sh"), *command(self.folder, server, TICKETS)], env=ENV,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(chance.uniform(0.1, 1.2))
            agent.kill()
            agent.wait()
        final = run(self.folder, server)
        self.assertEqual(final.returncode, 0, final.stderr)
        self.assertEqual(mistakes(server.ledger()), {})


if __name__ == "__main__":
    unittest.main()
