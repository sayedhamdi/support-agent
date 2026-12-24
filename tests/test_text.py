import string
import unittest

from agent import policy, replies
from agent.language import detect
from agent.llm import BadAnswer, parse
from agent.runner import Runner, _merge_refunds
from agent.safety import alarms
from agent.store import StateLocked, Store
from agent.understand import Understanding, answer_question, check_answer, split
from tests.helpers import ServerCase


class Language(unittest.TestCase):
    def test_code_overrules_the_model_when_the_text_is_clear(self):
        for text, expected in (("أريد إلغاء اشتراكي pay_1011", "ar"), ("n7eb nbattel l'abonnement", "ar"),
                               ("Je veux être remboursé pour mon abonnement", "fr"), ("I want to cancel my plan", "en")):
            wrong = "en" if expected != "en" else "fr"
            self.assertEqual(detect(text, wrong), expected, text)

    def test_model_decides_unclear_text(self):
        self.assertEqual(detect("ok", "en"), "en")
        self.assertEqual(detect("ok", "nonsense"), "fr")


class Safety(unittest.TestCase):
    def test_alarms(self):
        for text in ("Il me fait du chantage", "he said he will kill me", "she is 15 years old", "elle a 14 ans",
                     "يهددني بنشر صوري", "elle dit avoir 15 ans",
                     "he will send my pictures to my boss", "أريد إنهاء حياتي", "J'ai été victime d'un viol",
                     "he is waiting outside my house with a knife", "il me suit partout", "يلاحقني رجل في الشارع",
                     "I took pills", "she is in 9th grade", "je veux mettre fin à mes jours", "عمرها 15 سنة"):
            self.assertTrue(alarms(text), text)

    def test_everyday_language_is_not_an_alarm(self):
        for text in ("Je suis abonné depuis 10 ans", "Your prices are killing me", "I will sue you", "My account is 3 years old",
                     "How do I share my photos?",
                     "C'est une erreur mineure", "a minor issue with photos", "hit me up when it's fixed", "someone beat me to it",
                     "The violet theme is ugly", "Someone is following me on the app", "Remboursez-moi sinon je laisse un avis", "أريد إلغاء اشتراكي"):
            self.assertEqual(alarms(text), [], text)


class Replies(unittest.TestCase):
    def test_every_template_exists_in_every_language_with_the_same_blanks(self):
        def blanks(text):
            return {name for _, name, _, _ in string.Formatter().parse(text) if name}
        for key, versions in {**replies.TEMPLATES, **replies.LABELS}.items():
            self.assertEqual(set(versions), {"fr", "en", "ar"}, key)
            self.assertEqual(len({frozenset(blanks(t)) for t in versions.values()}), 1, key)

    def test_help_answers_are_checked(self):
        article = "Likes reset every day at midnight."
        good = "Vos likes sont remis à zéro tous les jours à minuit, pour vous et pour les autres."
        self.assertEqual(check_answer(good, article, "fr"), "")
        self.assertEqual(check_answer("Your likes are reset every day at midnight for you.", article, "fr"), "wrong language")
        self.assertIn("number", check_answer(good + " Vous en avez 50.", article, "fr"))
        self.assertIn("link", check_answer(good + " Voir https://x.y", article, "fr"))

    def test_one_accepted_refund_hides_the_refusals(self):
        yes = policy.Decision("refund_other", "", "resolved", "refund_done")
        no = policy.Decision("refund_renewal", "", "refused", "refund_used")
        self.assertEqual(_merge_refunds([no, yes]), [yes])
        also_no = policy.Decision("refund_other", "", "refused", "refund_too_old")
        self.assertEqual(_merge_refunds([no, also_no]), [no])


class Model(unittest.TestCase):
    def test_no_part_of_a_long_ticket_is_skipped(self):
        text = "".join(f"<{i}>" for i in range(3000))
        parts = split(text)
        self.assertTrue(all(len(p) <= 3000 for p in parts))
        self.assertTrue(all(any(f"<{i}>" in p for p in parts) for i in range(3000)))
        self.assertEqual(split("short"), ["short"])
        self.assertEqual(split(""), [""])

    def test_cut_off_answer_is_recovered_only_when_nothing_is_missing(self):
        self.assertEqual(parse('{"requests": ["question"], "search_words": "mute noti')["requests"], ["question"])
        for raw in ('{"requests": ["ques', '{"a": 1', "[]", ""):
            with self.assertRaises(BadAnswer):
                parse(raw)

    def test_customer_text_never_reaches_the_model_that_words_the_answer(self):
        seen = []

        class Llm:
            def ask(self, purpose, system, user, schema, log):
                seen.append((purpose, system + user))
                return {"article_ids": ["art_1"], "reply": "Vous pouvez changer vos photos dans votre profil."}

        class Api:
            def get(self, path, log, **query):
                article = {"id": "art_1", "title": "Photos", "body": "Open your profile."}
                return {"items": [article]} if "search" in path else article
        understood = Understanding("fr", False, ["question"], "photos", "MARKER summary")
        answer = answer_question(Llm(), Api(), "MARKER text", understood, lambda *a, **k: None)
        self.assertEqual(answer.sources, ["art_1"])
        self.assertEqual([p for p, _ in seen], ["pick_article", "answer"])
        self.assertNotIn("MARKER", seen[1][1])


class State(ServerCase, unittest.TestCase):
    def test_only_one_agent_per_state_folder(self):
        store = Store(self.folder)
        self.addCleanup(store.close)
        with self.assertRaises(StateLocked):
            Store(self.folder)

    def test_rejected_write_is_handed_to_a_human_and_never_announced(self):
        from agent.api import ApiRejected
        sent = []

        class Api:
            def post(self, path, body, key, log):
                if path == "/refunds":
                    raise ApiRejected(400, "invalid amount")
                sent.append(body)
                return {}
        store = Store(self.folder)
        self.addCleanup(store.close)
        runner = Runner(Api(), store, None, "summary")
        decision = policy.Decision("refund_other", "P2", "resolved", "refund_done", {"amount_cents": 1999, "currency": "EUR"},
                                   [policy.Action("refund", "/refunds", {"payment_id": "p", "amount_cents": 1999}, "p")])
        store.save_plan("T", "c", "en", runner.plan("T", "en", "Sam", [decision]))
        runner.execute("T", lambda *a, **k: None)
        self.assertEqual([b.get("priority") or b["status"] for b in sent], ["normal", "pending_review"])
        self.assertNotIn("refunded", sent[-1]["text"])
