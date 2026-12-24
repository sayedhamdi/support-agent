import unittest

from agent.api import Api, ApiRejected, ApiUnavailable
from tests.helpers import ServerCase

REFUND = {"ticket_id": "T", "payment_id": "pay_1012", "amount_cents": 1999}


class ApiTest(ServerCase, unittest.TestCase):
    def client(self, url):
        self.log = []
        return Api(url, sleep=lambda s: None), lambda step, data, ms=None: self.log.append(data)

    def test_lost_answers_never_apply_a_write_twice(self):
        lost = 0
        for seed in range(6):
            with self.subTest(seed=seed):
                server = self.serve(faults=True, seed=seed)
                api, log = self.client(server.url)
                self.assertEqual(api.post("/refunds", REFUND, "k", log)["status"], "accepted")
                self.assertEqual(len(server.ledger()), 1)
                lost += sum(e["status"] is None for e in self.log)
        self.assertGreater(lost, 0, "no seed dropped an answer, so this test proved nothing")

    def test_client_errors_are_not_retried(self):
        api, log = self.client(self.serve().url)
        with self.assertRaises(ApiRejected) as e:
            api.get("/customers/nobody", log)
        self.assertEqual((e.exception.status, len(self.log)), (404, 1))

    def test_gives_up_when_the_api_is_down(self):
        api, log = self.client("http://127.0.0.1:9")
        with self.assertRaises(ApiUnavailable):
            api.get("/health", log)
