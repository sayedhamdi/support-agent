"""The workflow for one ticket, and the pool that runs many customers at once.

    understand (model) -> safety -> facts (API) -> policy (code) -> save plan -> send writes, reply last
"""
from __future__ import annotations

import re
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Callable, List, Tuple

from agent import policy, replies, safety
from agent.api import Api, ApiRejected
from agent.language import detect
from agent.llm import BadAnswer
from agent.policy import Decision, parse_time
from agent.store import Store
from agent.understand import Understanding, answer_question, understand

NAMED_ID = re.compile(r"\b(?:pay|sub|cus)_\w+", re.I)
ABOUT_OWN_ACCOUNT = ("cancel_subscription", "delete_account", "my_subscription_question", "my_payments_question")
WORKERS = 8


class Runner:
    def __init__(self, api: Api, store: Store, llm, variant: str):
        self.api, self.store, self.llm, self.variant = api, store, llm, variant

    # --- many tickets ---
    def run(self, tickets: List[dict]) -> int:
        """Returns how many tickets could not be finished."""
        queues: dict = {}
        for ticket in {t["ticket_id"]: t for t in tickets}.values():  # a repeated ticket runs once
            queues.setdefault(str(ticket.get("customer_id")), []).append(ticket)
        with ThreadPoolExecutor(WORKERS) as pool:
            return sum(pool.map(self._customer, queues.values()))

    def _customer(self, tickets: List[dict]) -> int:
        """One customer's tickets run one after another: two at once could both see an unrefunded
        payment. Tickets that already have a plan go first, because their writes may be half sent."""
        failed = 0
        for ticket in sorted(tickets, key=lambda t: (not self.store.has_plan(t["ticket_id"]), str(t.get("created_at")), t["ticket_id"])):
            tid = ticket["ticket_id"]
            if self.store.is_done(tid):
                continue
            try:
                self.handle(ticket)
                print(f"{tid} done", flush=True)
            except Exception as e:  # one bad ticket must not stop the others
                failed += 1
                self.store.event(tid, "error", {"error": f"{type(e).__name__}: {e}"})
                print(f"{tid} not finished: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return failed

    # --- one ticket ---
    def handle(self, ticket: dict) -> None:
        tid = ticket["ticket_id"]
        log = partial(self.store.event, tid)
        if self.store.has_plan(tid):
            log("resumed", {"pending": [a["key"] for a in self.store.pending(tid)]})
        else:
            log("ticket", ticket)
            language, name, decisions = self.decide(ticket, log)
            for d in decisions:
                log("decision", {"request": d.request, "rule": d.rule, "facts": d.facts, "status": d.status,
                                 "actions": [f"{a.kind} {a.target}" for a in d.actions]})
            plan = self.plan(tid, language, name, decisions)
            log("plan", plan)
            self.store.save_plan(tid, str(ticket.get("customer_id")), language, plan)
        self.execute(tid, log)

    def decide(self, ticket: dict, log: Callable) -> Tuple[str, str, List[Decision]]:
        """Reads only. Returns the reply language, the customer's first name and the decisions."""
        text = ticket["text"] if isinstance(ticket.get("text"), str) else ""
        understood = self._understand(text, log)
        alarms = safety.alarms(text)
        log("safety", {"model": understood.in_danger if understood else None, "keywords": alarms})
        language = understood.language if understood else detect(text, "fr")
        if understood:  # after the corrections made by code, so it can differ from the model's raw answer
            log("understood", {"language": language, "requests": understood.requests})
        if alarms or (understood and understood.in_danger):
            # P6: nothing else happens, so we do not even look at the payments.
            return language, "", [policy.safety(alarms or ["flagged by the model"])]
        problem = _malformed(ticket)
        if problem:  # checked after safety, so that a danger in a broken ticket is still seen
            return language, "", [policy.hand_over("unknown", "malformed ticket", f"Malformed ticket: {problem}", "handed_over")]
        cid = ticket["customer_id"]
        if understood is None:
            return language, "", [policy.hand_over("unknown", "no usable model answer",
                                                   "The agent could not read this ticket", "handed_over")]
        try:
            customer = self.api.get(f"/customers/{cid}", log)
            payments = self.api.get(f"/customers/{cid}/payments", log)["items"]
            subscriptions = self.api.get(f"/customers/{cid}/subscriptions", log)["items"]
        except ApiRejected as e:
            return language, "", [policy.hand_over("unknown", "customer not readable", f"Customer lookup failed: {e}", "handed_over")]

        approvals = self.store.requested_approvals(cid)
        named = {m.lower() for m in NAMED_ID.findall(text)}
        named_payments = [i for i in named if i.startswith("pay_")]
        foreign = {i for i in named if not i.startswith("pay_")} - {cid} - {s["id"] for s in subscriptions}
        requests = understood.requests
        if foreign and any(r in ABOUT_OWN_ACCOUNT or r.startswith("refund_") for r in requests):
            # P1: the text names another customer or subscription, whatever the model made of it.
            log("foreign_ids", sorted(foreign))
            requests = ["for_someone_else"] + requests
        if "for_someone_else" in requests:
            # P1: refuse, and leave this customer's own money and account alone.
            requests = ["for_someone_else"] + [r for r in requests if r == "question"]
        decisions: List[Decision] = []
        for request in requests:
            if request.startswith("refund_"):
                decisions.append(policy.refund(request, payments, subscriptions, parse_time(ticket["created_at"]), named_payments,
                                               [a["payment_id"] for a in approvals if a["kind"] == "refund"]))
            elif request == "cancel_subscription":
                decisions.append(policy.cancel(subscriptions))
            elif request == "delete_account":
                decisions.append(policy.delete_account(any(a["kind"] == "account_deletion" for a in approvals)))
            elif request == "for_someone_else":
                decisions.append(policy.for_someone_else())
            elif request == "my_subscription_question":
                decisions.append(_fact(request, replies.describe_subscriptions(subscriptions, language)))
            elif request == "my_payments_question":
                decisions.append(_fact(request, replies.describe_payments(payments, language)))
            elif request == "question":
                decisions.append(self._question(text, understood, log))
            else:
                decisions.append(policy.unclear())
        return language, customer.get("first_name", ""), _merge_refunds(decisions)

    def _understand(self, text: str, log: Callable):
        if not text.strip():
            return Understanding(language="fr", in_danger=False, requests=["unclear"])
        try:
            return understand(self.llm, text, self.variant, log)
        except BadAnswer as e:
            log("bad_answer", {"purpose": "understand", "error": str(e)})
            return None

    def _question(self, text: str, understood: Understanding, log: Callable) -> Decision:
        try:
            answer = answer_question(self.llm, self.api, text, understood, log)
        except BadAnswer as e:
            log("bad_answer", {"purpose": "question", "error": str(e)})
            answer = None
        if not answer or not answer.sources:
            return policy.hand_over("question", "P7.no_article", "No help article answers this question")
        return Decision("question", "P7.article", "resolved", "text", {"text": answer.text}, sources=answer.sources)

    # --- the plan ---
    def plan(self, tid: str, language: str, name: str, decisions: List[Decision]) -> List[dict]:
        actions = [{"kind": a.kind, "path": a.path, "body": {"ticket_id": tid, **a.body}, "key": f"{tid}:{a.kind}:{a.target}"}
                   for a in policy.merge_actions(decisions)]
        sources = list(dict.fromkeys(s for d in decisions for s in d.sources))
        return actions + [_reply(tid, policy.overall_status(decisions), replies.compose(language, name, decisions), sources)]

    def execute(self, tid: str, log: Callable) -> None:
        """Send what is still pending, in order. Safe to repeat: keys and bodies come from the plan."""
        while self.store.pending(tid):
            action = self.store.pending(tid)[0]
            try:
                answer = self.api.post(action["path"], action["body"], action["key"], log)
            except ApiRejected as e:
                if e.status == 409 and action["kind"] == "cancel":
                    answer = "already cancelled"
                elif e.status == 422 and action["kind"] == "reply":
                    answer = "a reply was already sent"  # only possible if the state folder was lost
                elif action["kind"] in ("reply", "escalation"):
                    raise  # nothing safer to fall back to
                else:
                    self._fall_back(tid, action, str(e), log)
                    continue
            self.store.finish(action["id"], answer)
        log("done", {})

    def _fall_back(self, tid: str, action: dict, error: str, log: Callable) -> None:
        """The API refused a write that policy allows. Never tell the customer it was done: ask a human."""
        reason = f"The API rejected {action['kind']}: {error}"
        rest = [a for a in self.store.pending(tid) if a["id"] != action["id"] and a["kind"] not in ("reply", "escalation")]
        escalation = {"kind": "escalation", "path": "/escalations", "key": f"{tid}:escalation:rejected",
                      "body": {"ticket_id": tid, "priority": "normal", "reason": reason}}
        text = replies.compose(self.store.language(tid), "", [policy.hand_over("", "", "", "handed_over")])
        if any(a["key"] == escalation["key"] for a in self.store.pending(tid)):
            escalation = next(a for a in self.store.pending(tid) if a["key"] == escalation["key"])
        plan = rest + [escalation, _reply(tid, "pending_review", text, [])]
        log("fall_back", {"error": error, "plan": [a["key"] for a in plan]})
        self.store.replace_rest(tid, action["id"], error, plan)


def _malformed(ticket: dict) -> str:
    """What is missing or wrong in the ticket, or an empty string."""
    for name in ("customer_id", "text", "created_at"):
        if not isinstance(ticket.get(name), str):
            return f"{name} is missing or not text"
    try:
        parse_time(ticket["created_at"])
    except ValueError:
        return "created_at is not a date"
    return ""


def _reply(tid: str, status: str, text: str, sources: List[str]) -> dict:
    return {"kind": "reply", "path": "/replies", "key": f"{tid}:reply",
            "body": {"ticket_id": tid, "status": status, "text": text, "sources": sources}}


def _fact(request: str, text: str) -> Decision:
    return Decision(request, "P7.account_facts", "resolved", "text", {"text": text})


def _merge_refunds(decisions: List[Decision]) -> List[Decision]:
    """Several refund labels can describe one request. If one of them is accepted, drop the refusals."""
    refunds = [d for d in decisions if d.request.startswith("refund_")]
    if any(d.status != "refused" for d in refunds):
        dropped = [d for d in refunds if d.status == "refused"]
    else:
        dropped = refunds[1:]
    return [d for d in decisions if not any(d is x for x in dropped)]
