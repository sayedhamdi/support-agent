"""Which language to reply in. Code settles the obvious cases; the model's opinion decides the rest."""
from __future__ import annotations

import re

LANGUAGES = ("fr", "en", "ar")
ARABIC = re.compile(r"[\u0600-\u06FF]")
LATIN = re.compile(r"[A-Za-z\u00C0-\u017F]")
# Arabic typed in Latin letters uses digits as letters: "n7eb", "3andi", "9adech".
ARABIZI = re.compile(r"\b(?:[a-z]+[379][a-z]+|[379][a-z]{3,})\b", re.I)
COMMON = {
    "fr": set("je j'ai mon ma mes le la les des une est pas vous votre pour dans que qui et avec sur bonjour merci "
              "abonnement compte être suis veux voudrais comment ça ne du au".split()),
    "en": set("i my the is are you your for to and of in on it this that please how what have was want can do not "
              "me a hi hello thanks subscription account refund".split()),
}


def is_arabic(text: str) -> bool:
    return len(ARABIC.findall(text)) > len(LATIN.findall(text))


def detect(text: str, model_says: str) -> str:
    if is_arabic(text) or ARABIZI.search(text):
        return "ar"
    return french_or_english(text) or (model_says if model_says in LANGUAGES else "fr")


def french_or_english(text: str) -> str:
    """"fr", "en", or an empty string when the common words do not settle it."""
    words = re.findall(r"[a-zà-ÿ']+", text.lower().replace("’", "'"))
    fr, en = (sum(w in COMMON[lang] for w in words) for lang in ("fr", "en"))
    if fr >= 2 and fr >= 2 * en:
        return "fr"
    if en >= 2 and en >= 2 * fr:
        return "en"
    return ""
