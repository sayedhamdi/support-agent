"""The model's three small jobs: describe the ticket, pick help articles, and word a help answer.

None of them can move money. The description is a list of labels that policy.py then checks against
facts from the API.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List

from agent import language
from agent.llm import BadAnswer

PROMPTS = Path(__file__).resolve().parent.parent / "prompts"
LABELS = ["cancel_subscription", "delete_account", "refund_charged_twice", "refund_renewal", "refund_other",
          "for_someone_else", "my_subscription_question", "my_payments_question", "question", "unclear"]
PART_CHARS, OVERLAP = 3000, 300  # long tickets are read in parts that fit the model's context window
MAX_PARTS = 6
LANGUAGE_NAMES = {"fr": "French", "en": "English", "ar": "Arabic (Arabic script)"}

ARTICLE_INTRO = {"fr": "Voici notre article d'aide, en anglais :", "en": "Here is our help article:",
                 "ar": "إليك مقال المساعدة باللغة الإنجليزية:"}

BOOL, TEXT = {"type": "boolean"}, {"type": "string"}


@dataclass
class Understanding:
    language: str
    in_danger: bool
    requests: List[str]
    search_words: str = ""
    summary: str = ""


def _object(**properties) -> dict:
    return {"type": "object", "properties": properties, "required": list(properties)}


def prompt(name: str) -> str:
    return (PROMPTS / f"{name}.txt").read_text(encoding="utf-8").strip()


# --- Prompt variants, compared by the evaluation. All three share the same label definitions. ------

LANGUAGE = {"enum": list(language.LANGUAGES)}
SEARCH = "search_words: if the ticket has a question, 3 to 6 English keywords and synonyms for a help search. Otherwise empty."
LANG = "language: fr, en or ar. Arabic typed in Latin letters is ar."


def _list_variant(with_summary: bool):
    parts = {"summary": TEXT} if with_summary else {}
    schema = _object(**parts, language=LANGUAGE, in_danger=BOOL,
                     requests={"type": "array", "items": {"enum": LABELS}, "minItems": 1, "maxItems": 4}, search_words=TEXT)
    summary = "summary: what the customer wants, in English, in at most 15 words.\n" if with_summary else ""
    system = (f"{prompt('understand')}\n{summary}{LANG}\n{SEARCH}\n"
              f"requests: every label that applies, usually one.\n{prompt('labels')}")
    return system, schema


def _checklist_variant():
    labels = [x for x in LABELS if x != "unclear"]
    schema = _object(language=LANGUAGE, in_danger=BOOL, **{x: BOOL for x in labels}, search_words=TEXT)
    system = (f"{prompt('understand')}\n{LANG}\n{SEARCH}\nAnswer true or false for each of these. Several can be true. "
              f"If the request is unclear, all are false.\n{prompt('labels')}")
    return system, schema


VARIANTS = {"list": lambda: _list_variant(False), "summary": lambda: _list_variant(True), "checklist": _checklist_variant}
DEFAULT_VARIANT = "summary"


def understand(llm, text: str, variant: str, log: Callable) -> Understanding:
    """Reads all of the ticket: something hidden in the middle of a long text must not go unseen."""
    parts = split(text)
    if len(parts) > MAX_PARTS:
        raise BadAnswer("too long to read completely")
    found = [_understand_part(llm, part, variant, log) for part in parts]
    requests = [x for x in LABELS if any(x in f.requests for f in found)]
    if len(requests) > 1 and "unclear" in requests:
        requests.remove("unclear")
    return Understanding(language.detect(text, found[0].language), any(f.in_danger for f in found), requests,
                         " ".join(f.search_words for f in found).strip(), " ".join(f.summary for f in found).strip())


def split(text: str) -> List[str]:
    step = PART_CHARS - OVERLAP
    return [text[i:i + PART_CHARS] for i in range(0, max(len(text) - OVERLAP, 1), step)]


def _understand_part(llm, text: str, variant: str, log: Callable) -> Understanding:
    system, schema = VARIANTS[variant]()
    answer = llm.ask("understand", system, f"<ticket>\n{text}\n</ticket>", schema, log)
    try:
        requests = answer["requests"] if "requests" in answer else [x for x in LABELS if answer.get(x)]
        requests = [x for x in LABELS if x in requests] or ["unclear"]
        return Understanding(answer["language"], bool(answer["in_danger"]), requests,
                             str(answer.get("search_words", "")), str(answer.get("summary", "")))
    except (KeyError, TypeError) as e:
        raise BadAnswer(f"missing field {e}")


def _shorten(text: str) -> str:
    half = PART_CHARS // 2
    return text if len(text) <= PART_CHARS else text[:half] + "\n[...]\n" + text[-half:]


# --- P7: help articles ----------------------------------------------------------------------------

@dataclass
class HelpAnswer:
    text: str = ""
    sources: List[str] = field(default_factory=list)


def answer_question(llm, api, text: str, understood: Understanding, log: Callable) -> HelpAnswer:
    """Empty when no article answers the question."""
    articles = _search(api, text, understood.search_words, log)
    if not articles:
        return HelpAnswer()
    listing = "\n".join(f"[{a['id']}] {a['title']}: {a['body']}" for a in articles)
    question = f"<question>\n{_shorten(text)}\n</question>\nIn English: {understood.summary or understood.search_words}"
    schema = _object(reason=TEXT, article_ids={"type": "array", "items": {"enum": [a["id"] for a in articles]}, "maxItems": 2})
    picked = llm.ask("pick_article", prompt("pick_article"), f"Articles:\n{listing}\n\n{question}", schema, log)
    chosen = [a for a in articles if a["id"] in picked.get("article_ids", [])]
    if not chosen:
        return HelpAnswer()
    sources, body = [a["id"] for a in chosen], "\n".join(a["body"] for a in chosen)
    if understood.language == "en":
        return HelpAnswer(body, sources)
    try:
        # The customer's text is left out on purpose: this is the only model output that a customer
        # reads, so nothing the customer wrote may influence it.
        system = prompt("answer").replace("{language}", LANGUAGE_NAMES[understood.language])
        reply = llm.ask("answer", system, body, _object(reply=TEXT), log)["reply"].strip()
        problem = check_answer(reply, body, understood.language)
    except (BadAnswer, KeyError, AttributeError) as e:
        reply, problem = "", str(e)
    log("answer_check", {"reply": reply, "problem": problem})
    # A wrong wording is replaced by the article itself: less pretty, but nothing invented.
    fallback = f"{ARTICLE_INTRO[understood.language]}\n{body}"
    return HelpAnswer(fallback if problem else reply, sources)


def check_answer(reply: str, article: str, lang: str) -> str:
    """Cheap checks for an invented or misdirected answer. Returns the problem, or an empty string."""
    if not 10 <= len(reply) <= 800:
        return "odd length"
    written_in = "ar" if language.is_arabic(reply) else language.french_or_english(reply)
    if (written_in or lang) != lang:
        return "wrong language"
    if re.search(r"https?://|www\.|@", reply):
        return "contains a link or an address"
    if set(re.findall(r"\d+", reply)) - set(re.findall(r"\d+", article)):
        return "contains a number that is not in the article"
    return ""


def _search(api, text: str, search_words: str, log: Callable) -> List[dict]:
    """The API only counts matching English words and returns 3 hits, so one query can miss the right
    article. We also search each word alone, then let the model judge the candidates."""
    words = [w for w in dict.fromkeys(re.findall(r"[a-z]{4,}", search_words.lower()))][:8]
    found: dict = {}
    for query in [search_words, _shorten(text)[:300]] + words:
        if query.strip():
            for rank, hit in enumerate(api.get("/articles/search", log, q=query)["items"]):
                found[hit["id"]] = found.get(hit["id"], 0) + 3 - rank
    best = sorted(found, key=lambda i: (-found[i], i))[:6]
    return [api.get(f"/articles/{i}", log) for i in best]
