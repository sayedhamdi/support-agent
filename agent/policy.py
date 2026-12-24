"""The support policy (P1-P8) as pure functions: facts in, decisions out. No model, no network.

Each request in a ticket becomes one Decision. A Decision says which rule applied, which writes to
make, which reply status it leads to, and which reply template explains it to the customer.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Iterable, List, Optional

REFUND_LIMIT_CENTS = 5000
RENEWAL_MAX_DAYS = 14
DUPLICATE_WINDOW = timedelta(hours=1)


@dataclass
class Action:
    kind: str  # refund, cancel, approval, escalation
    path: str
    body: dict
    target: str  # makes the idempotency key unique within the ticket


@dataclass
class Decision:
    request: str
    rule: str
    status: str  # resolved, refused, need_info, pending_review
    template: str
    params: dict = field(default_factory=dict)
    actions: List[Action] = field(default_factory=list)
    facts: dict = field(default_factory=dict)  # what the rule looked at, for the trace
    sources: List[str] = field(default_factory=list)


def parse_time(value: str) -> datetime:
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


# --- P2 and P3: refunds ---------------------------------------------------------------------------

def refund(request: str, payments: List[dict], subscriptions: List[dict], ticket_date: datetime,
           named_ids: Iterable[str] = (), pending_approvals: Iterable[str] = ()) -> Decision:
    """Decide a refund request. `payments` must contain only the authenticated customer's payments."""
    named = set(named_ids)
    foreign = sorted(named - {p["id"] for p in payments})
    if foreign:  # P1: a payment id written in the ticket that is not on this account
        return _refuse(request, "P1.not_their_payment", "refund_not_yours", {"named": foreign})

    past = sorted((p for p in payments if parse_time(p["created_at"]) <= ticket_date),
                  key=lambda p: (parse_time(p["created_at"]), p["id"]))
    if not past:
        return _refuse(request, "P2.no_payment", "refund_no_payment", {})

    # A claim of a double charge is only checked as such. Other wordings are checked against both cases.
    checks = {"refund_charged_twice": [_duplicates], "refund_renewal": [_renewal]}.get(
        request, [_duplicates, _renewal])
    refusal = None
    for check in checks:
        due, rule, template, facts = check(past, subscriptions, ticket_date, named)
        if due:
            return _pay_back(request, rule, due, facts, set(pending_approvals))
        refusal = _refuse(request, rule, template, facts)
    return refusal


def _duplicates(past, subscriptions, ticket_date, named):
    """Two payments for the same product and amount, less than 1 hour apart: refund the later one."""
    rule, facts = "P2.duplicate_charge", {"groups": []}
    groups: List[List[dict]] = []
    for p in past:
        same = [g for g in groups if all(g[-1][k] == p[k] for k in ("product", "amount_cents", "currency"))]
        if same and parse_time(p["created_at"]) - parse_time(same[-1][-1]["created_at"]) < DUPLICATE_WINDOW:
            same[-1].append(p)
        else:
            groups.append([p])
    repeated = [g for g in groups if len(g) > 1 and (not named or named & {p["id"] for p in g})]
    for group in reversed(repeated):  # most recent first
        refunded = [p for p in group if _refunded(p)]
        facts["groups"].append({"payments": [p["id"] for p in group], "refunded": [p["id"] for p in refunded]})
        # One payment of the group is legitimate, whichever ones were refunded before.
        still_due = len(group) - 1 - len(refunded)
        if still_due > 0:
            open_payments = [p for p in group[1:] if not _refunded(p)]
            return open_payments[-still_due:], rule, "", facts
    return [], rule, "refund_already" if repeated else "refund_no_duplicate", facts


def _renewal(past, subscriptions, ticket_date, named):
    """The latest payment, at most 14 days old on the ticket's date, premium not used since."""
    rule, latest = "P2.unwanted_renewal", past[-1]
    # Usage is only known "since the last payment", so older payments never qualify. The only exception
    # is a double charge, where both payments belong to the same renewal.
    renewal = [p for p in past if p["product"] == latest["product"]
               and parse_time(latest["created_at"]) - parse_time(p["created_at"]) < DUPLICATE_WINDOW]
    open_payments = [p for p in renewal if not _refunded(p)]
    payment = open_payments[-1] if open_payments else latest
    age = (ticket_date.date() - parse_time(payment["created_at"]).date()).days
    usage = [s["premium_used_since_last_payment"] for s in subscriptions if s["plan"] == payment["product"]]
    # No subscription to check means we cannot prove that premium was unused.
    unused = bool(usage) and not any(usage)
    facts = {"payment": payment["id"], "amount_cents": payment["amount_cents"], "age_days": age,
             "premium_unused": unused, "refunded": _refunded(payment)}
    if named and payment["id"] not in named:
        return [], rule, "refund_too_old", {**facts, "named": sorted(named)}
    if _refunded(payment):
        return [], rule, "refund_already", facts
    if age > RENEWAL_MAX_DAYS:
        return [], rule, "refund_too_old", facts
    if not unused:
        return [], rule, "refund_used", facts
    return [payment], rule, "", facts


def _pay_back(request, rule, due: List[dict], facts, pending_approvals) -> Decision:
    """Usually one payment. After a triple charge there are two, and the limit then applies to their sum."""
    total = sum(p["amount_cents"] for p in due)
    params = {"amount_cents": total, "currency": due[0]["currency"]}
    facts = {**facts, "to_refund": [p["id"] for p in due], "total_cents": total, "limit_cents": REFUND_LIMIT_CENTS}
    bodies = {p["id"]: {"payment_id": p["id"], "amount_cents": p["amount_cents"]} for p in due}
    if total <= REFUND_LIMIT_CENTS and params["currency"] == "EUR":
        actions = [Action("refund", "/refunds", body, pid) for pid, body in bodies.items()]
        return Decision(request, rule, "resolved", "refund_done", params, actions, facts)
    # P3: above the limit, or in a currency the limit does not cover. A human decides on the full amount.
    # An earlier ticket may already have asked, so skip what is pending.
    actions = [Action("approval", "/approvals", {"kind": "refund", **body}, pid)
               for pid, body in bodies.items() if pid not in pending_approvals]
    return Decision(request, rule + "+P3.limit", "pending_review", "refund_approval", params, actions, facts)


def _refuse(request, rule, template, facts) -> Decision:
    return Decision(request, rule, "refused", template, facts=facts)


def _refunded(payment: dict) -> bool:
    return payment.get("refunded_cents", 0) > 0


# --- P4 to P8 -------------------------------------------------------------------------------------

def cancel(subscriptions: List[dict]) -> Decision:
    active = [s for s in subscriptions if s["status"] == "active"]
    facts = {"subscriptions": {s["id"]: s["status"] for s in subscriptions}}
    if not active:
        return Decision("cancel_subscription", "P4.nothing_active", "resolved", "cancel_already", facts=facts)
    if len(active) > 1:
        return Decision("cancel_subscription", "P4.several_active", "need_info", "cancel_which", facts=facts)
    sid = active[0]["id"]
    return Decision("cancel_subscription", "P4.cancel", "resolved", "cancel_done",
                    actions=[Action("cancel", f"/subscriptions/{sid}/cancel", {}, sid)], facts=facts)


def delete_account(already_requested: bool) -> Decision:
    actions = [] if already_requested else [
        Action("approval", "/approvals", {"kind": "account_deletion"}, "account_deletion")]
    return Decision("delete_account", "P5.account_deletion", "pending_review", "delete_approval",
                    actions=actions, facts={"already_requested": already_requested})


def for_someone_else() -> Decision:
    return _refuse("for_someone_else", "P1.someone_else", "someone_else", {})


def safety(reasons: List[str]) -> Decision:
    body = {"priority": "urgent", "reason": "Possible danger: " + ", ".join(reasons)}
    return Decision("safety", "P6.safety", "pending_review", "urgent",
                    actions=[Action("escalation", "/escalations", body, "urgent")], facts={"reasons": reasons})


def hand_over(request: str, rule: str, reason: str, template: str = "question_escalated") -> Decision:
    body = {"priority": "normal", "reason": reason}
    return Decision(request, rule, "pending_review", template,
                    actions=[Action("escalation", "/escalations", body, "normal")])


def unclear() -> Decision:
    return Decision("unclear", "P8.unclear", "need_info", "need_info")


def overall_status(decisions: List[Decision]) -> str:
    """P9: one status per ticket. "resolved" needs every request done, so any other status wins."""
    statuses = {d.status for d in decisions}
    return next((s for s in ("pending_review", "refused", "need_info") if s in statuses), "resolved")


def merge_actions(decisions: List[Decision]) -> List[Action]:
    """All writes of a ticket, without repeats (two wordings of one request lead to the same write)."""
    seen: dict = {}
    for action in (a for d in decisions for a in d.actions):
        seen.setdefault((action.kind, action.target), action)
    return list(seen.values())
