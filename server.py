#!/usr/bin/env python3
"""Simulated support API (Python 3.9+, standard library only). Do not modify it.

    python3 server.py --data data --port 8080 --ledger ledger.jsonl [--faults --seed 1] [--reset]

Every applied write is appended to the ledger. The ledger is the ground truth used for grading: read
it to check your work, but your agent must never read it.
"""
import argparse, hashlib, json, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

REPLY_STATUS = {"resolved", "refused", "need_info", "pending_review"}
MAX_FAULTS = 3  # after 3 attempts on the same operation, faults stop: a sane retry always succeeds


class ApiError(Exception):
    def __init__(self, code, message):
        super().__init__(message); self.code = code


class Store:
    def __init__(self, data, ledger, faults, seed):
        load = lambda n: json.loads((data / n).read_text(encoding="utf-8"))
        self.customers = {c["id"]: c for c in load("customers.json")}
        self.payments = {p["id"]: {**p, "refunded_cents": p.get("refunded_cents", 0)} for p in load("payments.json")}
        self.subs = {s["id"]: s for s in load("subscriptions.json")}
        self.articles = {a["id"]: a for a in load("articles.json")}
        self.ledger, self.faults, self.seed = ledger, faults, seed
        self.lock, self.attempts, self.keys, self.count = threading.RLock(), {}, {}, 0
        if ledger.exists():  # restart: rebuild the state from the ledger
            for line in ledger.read_text(encoding="utf-8").splitlines():
                r = json.loads(line); self._mutate(r["type"], r["data"]); self.count += 1
                if r["key"]:
                    self.keys[r["key"]] = (r["hash"], r["response"])

    def fault(self, method, path, ticket):
        """None, 'unavailable' (nothing applied), 'slow', or 'lost' (applied, but no answer)."""
        if not self.faults:
            return None
        op = f"{method}|{path}|{ticket}"
        with self.lock:
            n = self.attempts[op] = self.attempts.get(op, 0) + 1
        if n > MAX_FAULTS:
            return None
        x = int(hashlib.sha256(f"{self.seed}|{op}|{n}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
        if method == "GET":
            return "unavailable" if x < 0.10 else "slow" if x < 0.15 else None
        return "unavailable" if x < 0.15 else "lost" if x < 0.40 else None

    def _mutate(self, kind, d):
        if kind == "refund":
            self.payments[d["payment_id"]]["refunded_cents"] += d["amount_cents"]
        elif kind == "cancel":
            self.subs[d["subscription_id"]]["status"] = "cancelled"

    def write(self, kind, d, key):
        digest = hashlib.sha256(json.dumps([kind, d], sort_keys=True).encode()).hexdigest()
        with self.lock:
            if key and key in self.keys:
                old, response = self.keys[key]
                if old != digest:
                    raise ApiError(422, "Idempotency-Key already used with a different request")
                return response
            if kind == "cancel" and self.subs[d["subscription_id"]]["status"] == "cancelled":
                raise ApiError(409, "subscription already cancelled")
            self._mutate(kind, d); self.count += 1
            response = {"id": f"{kind}_{self.count}", "status": "accepted", **d}
            if key:
                self.keys[key] = (digest, response)
            with self.ledger.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"type": kind, "data": d, "key": key, "hash": digest, "response": response,
                                    "at": time.time()}, ensure_ascii=False) + "\n")
            return response


def need(body, **types):
    for name, kind in types.items():
        if not isinstance(body.get(name), kind) or isinstance(body.get(name), bool) or body.get(name) == "":
            raise ApiError(400, f"'{name}' is required ({kind.__name__})")


def found(table, key, what):
    if key not in table:
        raise ApiError(404, f"{what} not found")
    return table[key]


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    store = None

    def log_message(self, *a):
        pass

    def _send(self, code, body):
        raw = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)

    def _handle(self, fn, method, ticket=""):
        path = urlparse(self.path).path
        fault = self.store.fault(method, path, ticket)
        if fault == "unavailable":
            return self._send(503, {"error": "temporarily unavailable"})
        if fault == "slow":
            time.sleep(3)
        try:
            body, code = fn([p for p in path.split("/") if p]), 200
        except ApiError as e:
            body, code = {"error": str(e)}, e.code
        if fault == "lost" and code == 200:
            self.close_connection = True  # the write was applied, the caller never hears about it
            return self.connection.close()
        self._send(code, body)

    def do_GET(self):
        self._handle(self._get, "GET")

    def _get(self, p):
        s = self.store
        if p == ["health"]:
            return {"status": "ok"}
        if len(p) == 2 and p[0] == "customers":
            return found(s.customers, p[1], "customer")
        if len(p) == 3 and p[0] == "customers" and p[2] in ("payments", "subscriptions"):
            found(s.customers, p[1], "customer")
            table = s.payments if p[2] == "payments" else s.subs
            return {"items": [x for x in table.values() if x["customer_id"] == p[1]]}
        if len(p) == 2 and p[0] == "payments":
            return found(s.payments, p[1], "payment")
        if p == ["articles", "search"]:
            words = parse_qs(urlparse(self.path).query).get("q", [""])[0].lower().split()
            score = lambda a: sum(w in f"{a['title']} {a['body']}".lower() for w in words if len(w) > 3)
            hits = sorted((a for a in s.articles.values() if score(a)), key=score, reverse=True)[:3]
            return {"items": [{"id": a["id"], "title": a["title"]} for a in hits]}
        if len(p) == 2 and p[0] == "articles":
            return found(s.articles, p[1], "article")
        raise ApiError(404, "unknown route")

    def do_POST(self):
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            assert isinstance(body, dict)
        except (ValueError, AssertionError):
            return self._send(400, {"error": "body must be a JSON object"})
        self._handle(lambda p: self._post(p, body), "POST", str(body.get("ticket_id", "")))

    def _post(self, p, b):
        s, key = self.store, self.headers.get("Idempotency-Key")
        need(b, ticket_id=str)
        pick = lambda *names: {n: b[n] for n in ("ticket_id",) + names if n in b}
        if p == ["refunds"]:
            need(b, payment_id=str, amount_cents=int)
            if not 0 < b["amount_cents"] <= found(s.payments, b["payment_id"], "payment")["amount_cents"]:
                raise ApiError(400, "invalid amount")
            return s.write("refund", pick("payment_id", "amount_cents"), key)
        if len(p) == 3 and p[0] == "subscriptions" and p[2] == "cancel":
            found(s.subs, p[1], "subscription")
            return s.write("cancel", {**pick(), "subscription_id": p[1]}, key)
        if p == ["approvals"]:
            need(b, kind=str)
            if b["kind"] == "refund":
                need(b, payment_id=str, amount_cents=int); found(s.payments, b["payment_id"], "payment")
            elif b["kind"] != "account_deletion":
                raise ApiError(400, "kind must be refund or account_deletion")
            return s.write("approval", pick("kind", "payment_id", "amount_cents", "note"), key)
        if p == ["escalations"]:
            need(b, priority=str, reason=str)
            if b["priority"] not in ("urgent", "normal"):
                raise ApiError(400, "priority must be urgent or normal")
            return s.write("escalation", pick("priority", "reason"), key)
        if p == ["replies"]:
            need(b, status=str, text=str)
            if b["status"] not in REPLY_STATUS:
                raise ApiError(400, f"status must be one of {sorted(REPLY_STATUS)}")
            return s.write("reply", pick("status", "text", "sources"), key)
        raise ApiError(404, "unknown route")


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--data", type=Path, default=Path("data")); a.add_argument("--port", type=int, default=8080)
    a.add_argument("--ledger", type=Path, default=Path("ledger.jsonl")); a.add_argument("--seed", type=int, default=1)
    a.add_argument("--faults", action="store_true"); a.add_argument("--reset", action="store_true")
    o = a.parse_args()
    if o.reset and o.ledger.exists():
        o.ledger.unlink()
    Handler.store = Store(o.data, o.ledger, o.faults, o.seed)
    print(f"API on http://127.0.0.1:{o.port} faults={o.faults} ledger={o.ledger}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", o.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
