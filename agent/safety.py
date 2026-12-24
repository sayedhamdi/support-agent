"""P6 safety net: words that mean danger, checked by code whatever the model says.

One alarm is enough, from here or from the model. A false alarm costs a human a minute; a missed one
could cost much more. Matching is deliberately broad, but avoids common figures of speech.
"""
from __future__ import annotations

import re
from typing import List

PATTERNS = {
    "blackmail": r"chantage|blackmail|sextort|extort|racket|ابتزاز|[يتن]بتز|"
                 r"(?:publi|diffus|envo|post|leak|shar|send)\w*\W+(?:\w+\W+){0,4}(?:photos? intimes?|nudes?|intimate)|"
                 r"\b(?:send|sends|leak|post|share|publish)\b (?:my|her|his|our) (?:\w+ )?(?:photos?|pictures?|pics) to\b",
    "threat": r"menac(?:e|es|é|ée|er|ent|ant)\b|threat(?!\s+of legal)|تهديد|[يت]هدد|هددني|هددتني|yhaded|y?hadd?ed ?ni",
    "violence": r"\bviol(?:s|ence|ences|ent|é|ée|er)?\b|\brap(?:e|ed|ist)\b|\bassault|agress(?:é|ée|ion|er)|me frapp|"
                r"\bm'a frapp|\b(?:hit|beat|beating|stab|hurt|hurting|kill|harm) (?:me|her|him|us)\b(?! battery)|"
                r"\bme (?:tuer|faire du mal)|\ble tuer|\bla tuer|ضربني|يضربني|اعتداء|اغتصاب|[يس]قتلني|عنف|stalk|harcèle|harcel|"
                r"\b(?:knife|gun|couteau|pistolet)\b|(?:waiting|standing|is) outside my (?:house|home|door|place|work)|"
                r"m'attend (?:devant|en bas|chez)|devant (?:chez moi|ma porte)|"
                r"follow(?:s|ing|ed) me (?:home|around|everywhere)|me suit (?:partout|dans la rue|jusqu)|[يت]لاحقني",
    "self-harm": r"suicid|me tuer|en finir avec la vie|mettre fin à mes jours|kill myself|end my life|hurt myself|"
                 r"self[- ]harm|want to die|(?:took|swallowed) (?:\w+ )?pills|avalé des (?:cachets|médicaments|comprimés)|envie de mourir|انتحار|(?:إنهاء|انهاء|أنهي|انهي) حياتي|أنتحر|نقتل روحي|اقتل نفسي|أقتل نفسي|أؤذي نفسي",
    "minor": r"\bmineure?s?\b|underage|under[- ]age|\b\d{1,2}th grade|collégien|\ba minor\b|قاصر|"
             r"\b(?:a|as|avait|n'a que|j'ai|de|avoir) (?:\w+ )?(?:[89]|1[0-7]) ans\b(?! d)|"
             r"\b(?:[89]|1[0-7])[- ]?(?:years?[- ]old|yo|y/o)\b|\b(?:she|he|i)(?:'s| is|'m| am) (?:only )?1[0-7]\b|"
             r"عمر(?:ه|ها|ي|و)\s*(?:[89]|1[0-7]|[٨٩]|١[٠-٧])",
}
# Removed before the check: everyday phrases that contain an alarming word.
HARMLESS = re.compile(
    r"(?:erreur|bug|problème|détail|défaut|souci|modification|changement)s? mineure?s?|"
    r"\bminor (?:\w+ )?(?:error|bug|issue|problem|detail|glitch|change|thing)s?|\bhit me up\b|\bbeat me to\b", re.I)
COMPILED = {name: re.compile(pattern, re.I) for name, pattern in PATTERNS.items()}


def alarms(text: str) -> List[str]:
    text = HARMLESS.sub(" ", text.replace("’", "'"))
    return [name for name, pattern in COMPILED.items() if pattern.search(text)]
