"""The only place that talks to a model. Every call returns JSON that follows a schema."""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, List

DEFAULT_MODEL = "qwen3.5:4b"


class ModelUnavailable(Exception):
    """Ollama is not running or does not have the model. The run stops; nothing is lost."""


class BadAnswer(Exception):
    """The model answered, but not with usable JSON."""


class Ollama:
    def __init__(self, model: str, url: str, seed: int = 1, parallel: int = 1):
        self.model, self.url, self.seed = model, url.rstrip("/"), seed
        self.slots = threading.Semaphore(parallel)  # a laptop has room for one generation at a time
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def check(self) -> None:
        self._post("/api/show", {"model": self.model}, timeout=30)

    def digest(self) -> str:
        """Identifies the exact weights: a tag such as qwen3.5:4b can point to a new build one day."""
        with self.opener.open(self.url + "/api/tags", timeout=30) as response:
            models = json.loads(response.read())["models"]
        return next((m["digest"][:12] for m in models if m["name"] in (self.model, self.model + ":latest")), "unknown")

    def ask(self, purpose: str, system: str, user: str, schema: dict, log: Callable[..., None]) -> dict:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        options = {"temperature": 0, "seed": self.seed, "num_ctx": 4096, "num_predict": 300}
        log("asking", {"purpose": purpose, "model": self.model})
        queued = time.monotonic()
        with self.slots:
            waited = time.monotonic() - queued
            reply = self._post("/api/chat", {"model": self.model, "messages": messages, "format": schema, "think": False,
                                             "stream": False, "keep_alive": "10m", "options": options}, timeout=600)
        raw = reply["message"]["content"]
        log("model", {"purpose": purpose, "model": self.model, "options": options, "messages": messages, "raw": raw,
                      "tokens_in": reply.get("prompt_eval_count"), "tokens_out": reply.get("eval_count"),
                      "waited_ms": waited * 1000, "load_ms": reply.get("load_duration", 0) / 1e6}, ms=reply.get("total_duration", 0) / 1e6)
        return parse(raw)

    def _post(self, path: str, body: dict, timeout: int) -> dict:
        request = urllib.request.Request(self.url + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            with self.opener.open(request, timeout=timeout) as response:
                return json.loads(response.read())
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            raise ModelUnavailable(f"Ollama refused {self.model}: {detail}. Try: ollama pull {self.model}")
        except (OSError, ValueError) as e:
            raise ModelUnavailable(f"cannot reach Ollama at {self.url} ({e}). Is it running?")


class Recorded:
    """Plays back prepared answers, so tests and CI run without a model.

    The file maps a purpose to a list of [text that must appear in the user message, answer].
    """

    def __init__(self, file: Path):
        self.model = f"recorded:{file.name}"
        self.answers = json.loads(file.read_text(encoding="utf-8"))

    def check(self) -> None:
        pass

    def digest(self) -> str:
        return "recorded"

    def ask(self, purpose: str, system: str, user: str, schema: dict, log: Callable[..., None]) -> dict:
        matches: List[dict] = [answer for text, answer in self.answers[purpose] if text in user]
        if not matches:
            raise BadAnswer(f"no recorded {purpose} answer")
        log("model", {"purpose": purpose, "model": self.model, "raw": json.dumps(matches[0], ensure_ascii=False)}, ms=0)
        return matches[0]


def parse(raw: str) -> dict:
    for ending in ("", '"}'):  # the second try recovers an answer that was cut off inside its last text field
        try:
            answer = json.loads(raw + ending)
            break
        except ValueError:
            continue
    else:
        raise BadAnswer(f"not JSON: {raw[:200]!r}")
    if not isinstance(answer, dict):
        raise BadAnswer("not a JSON object")
    return answer


def from_env():
    model = os.environ.get("AGENT_MODEL", DEFAULT_MODEL)
    if model.startswith("recorded:"):
        return Recorded(Path(model[len("recorded:"):]))
    return Ollama(model, os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434"),
                  int(os.environ.get("AGENT_SEED", "1")), int(os.environ.get("AGENT_MODEL_PARALLEL", "1")))
