import unittest
from datetime import datetime, timedelta, timezone

from agent import policy

NOW = datetime(2027, 1, 15, 12, tzinfo=timezone.utc)


def pay(pid, ago, cents=1999, refunded=0, product="premium_monthly", currency="EUR"):
    return {"id": pid, "customer_id": "c", "amount_cents": cents, "currency": currency, "product": product,
            "created_at": (NOW - ago).strftime("%Y-%m-%dT%H:%M:%SZ"), "refunded_cents": refunded}


def sub(used=False, plan="premium_monthly", status="active", sid="sub_1"):
    return {"id": sid, "plan": plan, "status": status, "premium_used_since_last_payment": used}


def h(hours):
    return timedelta(hours=hours)


def d(days):
    return timedelta(days=days)


class Refunds(unittest.TestCase):
    def decide(self, request, payments, subs=(sub(),), **kw):
        return [policy.refund(request, payments, list(subs), NOW, **kw)]

    def assertRefunds(self, decisions, *ids):
        writes = [a for x in decisions for a in x.actions]
        self.assertEqual([(a.kind, a.body["payment_id"]) for a in writes], [("refund", i) for i in ids])

    def assertRefused(self, decisions, template):
        self.assertEqual([(x.status, x.template, x.actions) for x in decisions], [("refused", template, [])])

    def test_duplicate_refunds_the_later_payment_even_if_premium_was_used(self):
        self.assertRefunds(self.decide("refund_charged_twice", [pay("b", h(15)), pay("a", h(15.5))], [sub(True)]), "b")

    def test_payments_exactly_one_hour_apart_are_not_duplicates(self):
        self.assertRefused(self.decide("refund_charged_twice", [pay("a", h(11)), pay("b", h(10))]), "refund_no_duplicate")

    def test_different_amount_or_product_is_not_a_duplicate(self):
        for other in (pay("b", h(10), cents=999), pay("b", h(10), product="boost")):
            self.assertRefused(self.decide("refund_charged_twice", [pay("a", h(10.1)), other]), "refund_no_duplicate")

    def test_duplicate_already_settled_whichever_half_was_refunded(self):
        for a, b in ((0, 1999), (1999, 0)):
            payments = [pay("a", h(10.1), refunded=a), pay("b", h(10), refunded=b)]
            self.assertRefused(self.decide("refund_charged_twice", payments), "refund_already")

    def test_triple_charge_keeps_one_payment(self):
        payments = [pay("a", h(10.2)), pay("b", h(10.1)), pay("c", h(10))]
        self.assertRefunds(self.decide("refund_charged_twice", payments), "b", "c")

    def test_limit_applies_to_the_sum_of_several_duplicates(self):
        payments = [pay("a", h(10.2), cents=3000), pay("b", h(10.1), cents=3000), pay("c", h(10), cents=3000)]
        [decision] = self.decide("refund_charged_twice", payments)
        self.assertEqual([(a.kind, a.target) for a in decision.actions], [("approval", "b"), ("approval", "c")])
        self.assertEqual(decision.params["amount_cents"], 6000)

    def test_false_double_charge_claim_is_not_turned_into_a_renewal_refund(self):
        self.assertRefused(self.decide("refund_charged_twice", [pay("a", d(2))]), "refund_no_duplicate")

    def test_renewal_age_limit(self):
        self.assertRefunds(self.decide("refund_renewal", [pay("a", d(14))]), "a")
        self.assertRefused(self.decide("refund_renewal", [pay("a", d(15))]), "refund_too_old")

    def test_renewal_used_or_unknown_usage(self):
        self.assertRefused(self.decide("refund_renewal", [pay("a", d(2))], [sub(True)]), "refund_used")
        self.assertRefused(self.decide("refund_renewal", [pay("a", d(2))], []), "refund_used")

    def test_renewal_only_looks_at_the_latest_payment(self):
        payments = [pay("a", d(10)), pay("b", d(3), refunded=1999)]
        self.assertRefused(self.decide("refund_renewal", payments), "refund_already")

    def test_generic_refund_checks_both_cases(self):
        self.assertRefunds(self.decide("refund_other", [pay("a", h(10.1)), pay("b", h(10))], [sub(True)]), "b")
        self.assertRefunds(self.decide("refund_other", [pay("a", d(3))]), "a")
        self.assertRefused(self.decide("refund_other", [pay("a", d(90))]), "refund_too_old")

    def test_named_payment_must_belong_to_the_customer(self):
        self.assertRefused(self.decide("refund_renewal", [pay("a", d(2))], named_ids=["pay_9"]), "refund_not_yours")

    def test_naming_an_old_payment_does_not_refund_the_latest(self):
        payments = [pay("old", d(40)), pay("new", d(2))]
        self.assertRefused(self.decide("refund_renewal", payments, named_ids=["old"]), "refund_too_old")

    def test_no_payment_and_future_payment(self):
        self.assertRefused(self.decide("refund_other", []), "refund_no_payment")
        self.assertRefused(self.decide("refund_renewal", [pay("a", d(-1))]), "refund_no_payment")

    def test_limit(self):
        self.assertRefunds(self.decide("refund_renewal", [pay("a", d(2), cents=5000)]), "a")
        for payment in (pay("a", d(2), cents=5001), pay("a", d(2), currency="TND")):
            [decision] = self.decide("refund_renewal", [payment])
            self.assertEqual(decision.status, "pending_review")
            self.assertEqual([(a.kind, a.body["amount_cents"]) for a in decision.actions],
                             [("approval", payment["amount_cents"])])

    def test_approval_is_not_requested_twice(self):
        [decision] = self.decide("refund_renewal", [pay("a", d(2), cents=8999)], pending_approvals=["a"])
        self.assertEqual((decision.status, decision.actions), ("pending_review", []))


class OtherRules(unittest.TestCase):
    def test_cancel(self):
        self.assertEqual(policy.cancel([sub()]).actions[0].path, "/subscriptions/sub_1/cancel")
        self.assertEqual(policy.cancel([sub(status="cancelled")]).actions, [])
        self.assertEqual(policy.cancel([sub(), sub(sid="sub_2")]).status, "need_info")

    def test_overall_status_is_resolved_only_if_everything_is(self):
        done, no = policy.cancel([sub()]), policy.for_someone_else()
        self.assertEqual(policy.overall_status([done]), "resolved")
        self.assertEqual(policy.overall_status([done, no]), "refused")
        self.assertEqual(policy.overall_status([done, no, policy.delete_account(False)]), "pending_review")

    def test_same_write_is_planned_once(self):
        self.assertEqual(len(policy.merge_actions([policy.cancel([sub()]), policy.cancel([sub()])])), 1)
