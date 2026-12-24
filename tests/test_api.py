import json
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from agent import api as api_module
from agent.api import Api, ApiRejected, ApiUnavailable
from tests.helpers import ServerCase

REFUND = {"ticket_id": "T", "payment_id": "pay_1012", "amount_cents": 1999}


class ApiTest(ServerCase, unittest.TestCase):
    def client(self, url):
        self.log = []
        return Api(url, sleep=lambda s: None), lambda step, data, ms=None: self.log.append(data) if step == "api" else None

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

    def test_an_answer_slower_than_the_timeout_is_retried_with_the_same_key(self):
        keys = []

        class Slow(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                keys.append(self.headers["Idempotency-Key"])
                if len(keys) == 1:
                    time.sleep(0.5)
                    return
                body = json.dumps({"status": "accepted"}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass
        with mock.patch("socket.getfqdn", lambda name="": name):  # see tests/helpers.py
            server = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        api, log = self.client(f"http://127.0.0.1:{server.server_port}")
        with mock.patch.object(api_module, "TIMEOUT_S", 0.2):
            self.assertEqual(api.post("/refunds", REFUND, "k", log), {"status": "accepted"})
        self.assertEqual(keys, ["k", "k"])
