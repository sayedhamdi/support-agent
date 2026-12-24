"""HTTP client for the support API: timeouts, retries and idempotency keys.

A write is always sent with an Idempotency-Key, so sending it again after a lost answer is safe:
the server returns its first response instead of applying the write twice.
"""
from __future__ import annotations

import http.client
import json
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Optional

TIMEOUT_S = 10  # the API can take 3 s to answer
MAX_ATTEMPTS = 10
RETRY_STATUS = {429, 500, 502, 503, 504}

Log = Callable[..., None]


class ApiUnavailable(Exception):
    """Every attempt failed. The ticket stays unfinished and the next run picks it up."""


class ApiRejected(Exception):
    """A 4xx answer: sending the same request again would not help."""

    def __init__(self, status: int, message: str):
        super().__init__(f"{status}: {message}")
        self.status = status


class Api:
    def __init__(self, base_url: str, sleep: Callable[[float], None] = time.sleep):
        self.base_url = base_url.rstrip("/")
        self.sleep = sleep
        # Ignore proxy settings: the API is local.
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def get(self, path: str, log: Log, **query: str) -> Any:
        if query:
            path += "?" + urllib.parse.urlencode(query)
        return self._call("GET", path, None, None, log)

    def post(self, path: str, body: dict, key: str, log: Log) -> Any:
        return self._call("POST", path, body, key, log)

    def _call(self, method: str, path: str, body: Optional[dict], key: Optional[str], log: Log) -> Any:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if method == "POST":  # so that a write interrupted by a crash still shows up in the trace
                log("sending", {"path": path, "key": key, "attempt": attempt})
            started = time.monotonic()
            status, answer, problem = self._once(method, path, body, key)
            log("api", {"method": method, "path": path, "body": body, "key": key, "attempt": attempt,
                        "status": status, "problem": problem, "answer": answer},
                ms=(time.monotonic() - started) * 1000)
            if status == 200 and problem is None:
                return answer
            if status is not None and status != 200 and status not in RETRY_STATUS:
                raise ApiRejected(status, str(answer))
            if attempt < MAX_ATTEMPTS:
                # Exponential backoff with jitter, so parallel tickets do not retry in step.
                self.sleep(min(5.0, 0.1 * 2 ** attempt) * random.uniform(0.5, 1.0))
        raise ApiUnavailable(f"{method} {path} failed {MAX_ATTEMPTS} times, last problem: {problem or status}")

    def _once(self, method: str, path: str, body: Optional[dict], key: Optional[str]):
        """One attempt. Returns (http status or None, parsed answer, problem or None)."""
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Idempotency-Key"] = key
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base_url + path, data, headers, method=method)
        try:
            with self.opener.open(request, timeout=TIMEOUT_S) as response:
                return response.status, json.loads(response.read()), None
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace"), f"HTTP {e.code}"
        except (OSError, http.client.HTTPException, ValueError) as e:
            # Connection refused, dropped or timed out, or a cut-off body. A write may have been applied.
            return None, None, f"no usable answer ({type(e).__name__})"
