"""Language detection for mixed-script, code-switched esports chat.

Strategy: script coverage first (unambiguous for Indic scripts), then a romanised
lexicon for Latin text. A message with Latin script and a meaningful share of
romanised Hindi tokens is labelled ``hi-Latn`` (Hinglish) rather than being forced
into ``en`` or ``hi``. Mixed scripts return ``mixed``.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.analytics.cleaning import tokenize

# Unicode blocks → BCP-47-ish codes we store.
_SCRIPTS: list[tuple[int, int, str]] = [
    (0x0900, 0x097F, "hi"),   # Devanagari (Hindi, Marathi)
    (0x0980, 0x09FF, "bn"),   # Bengali
    (0x0A00, 0x0A7F, "pa"),   # Gurmukhi
    (0x0A80, 0x0AFF, "gu"),   # Gujarati
    (0x0B00, 0x0B7F, "or"),   # Odia
    (0x0B80, 0x0BFF, "ta"),   # Tamil
    (0x0C00, 0x0C7F, "te"),   # Telugu
    (0x0C80, 0x0CFF, "kn"),   # Kannada
    (0x0D00, 0x0D7F, "ml"),   # Malayalam
    (0x0600, 0x06FF, "ur"),   # Arabic script (Urdu)
    (0x0041, 0x024F, "latn"), # Latin incl. extended
]

# High-signal romanised Hindi/Hinglish markers. Kept tight on purpose: a single
# "bhai" should not flip a fully English sentence, but two or three markers should.
HINGLISH_MARKERS: set[str] = {
    "hai", "hain", "nahi", "nhi", "kya", "kyu", "kyun", "aur", "bhai", "yaar",
    "mera", "tera", "apna", "hum", "tum", "aap", "kar", "karo", "karna",
    "raha", "rahi", "rhe", "gaya", "gayi", "diya", "liya", "acha", "accha",
    "bahut", "bhot", "bohot", "mast", "bakwas", "bekar", "matlab", "abhi",
    "phir", "fir", "sab", "kuch", "koi", "jaldi", "dekho", "dekh", "chalo",
    "wala", "wali", "kaise", "kaisa", "kitna", "thoda", "zyada", "jyada",
    "bilkul", "ekdum", "sahi", "galat", "jeet", "haar", "khela", "khelo",
    "banda", "log", "logo", "kro", "krna", "hoga", "hogi", "tha", "thi",
    "jaisa", "waise", "isliye", "lekin", "magar", "toh", "bas", "ho",
}

# Romanised markers for other Indian languages (small but useful).
_ROMAN_MARKERS: dict[str, set[str]] = {
    "ta-Latn": {"enna", "romba", "nalla", "vanakkam", "seri", "illa", "machan", "da"},
    "te-Latn": {"anna", "bagundi", "cheppu", "ledu", "emiti", "chala", "ra", "adhi"},
    "kn-Latn": {"chennagide", "guru", "yenu", "illa", "madi", "hogu", "bere"},
    "ml-Latn": {"machane", "adipoli", "ente", "alle", "ille", "chetta", "polichu"},
    "bn-Latn": {"bhalo", "dada", "kemon", "acche", "kore", "hobe", "ki re"},
}

_MIN_TOKENS_FOR_LATIN_CALL = 2


@dataclass(slots=True)
class LanguageResult:
    language: str
    confidence: float
    scripts: dict[str, float]


def _script_profile(text: str) -> dict[str, float]:
    counts: dict[str, int] = {}
    total = 0
    for char in text:
        if not char.isalpha():
            continue
        code = ord(char)
        for low, high, label in _SCRIPTS:
            if low <= code <= high:
                counts[label] = counts.get(label, 0) + 1
                total += 1
                break
    if not total:
        return {}
    return {label: count / total for label, count in counts.items()}


def detect(text: str) -> LanguageResult:
    profile = _script_profile(text)
    if not profile:
        # Emoji-only or numeric-only message: no linguistic content to attribute.
        return LanguageResult("und", 0.2, {})

    indic = {k: v for k, v in profile.items() if k != "latn"}
    latin_share = profile.get("latn", 0.0)

    # Mixed script (e.g. Devanagari + Latin) is extremely common in Indian chat.
    if indic and latin_share >= 0.25:
        dominant = max(indic.items(), key=lambda kv: kv[1])
        if dominant[0] == "hi":
            return LanguageResult("hi-Latn", 0.75, profile)
        return LanguageResult("mixed", 0.6, profile)

    if indic:
        code, share = max(indic.items(), key=lambda kv: kv[1])
        return LanguageResult(code, min(0.99, 0.6 + share * 0.4), profile)

    # Pure Latin: decide between English and romanised Indian languages.
    tokens = tokenize(text)
    if len(tokens) < _MIN_TOKENS_FOR_LATIN_CALL:
        single = tokens[0] if tokens else ""
        if single in HINGLISH_MARKERS:
            return LanguageResult("hi-Latn", 0.55, profile)
        return LanguageResult("en", 0.45, profile)

    token_set = set(tokens)
    hinglish_hits = sum(1 for t in tokens if t in HINGLISH_MARKERS)
    hinglish_ratio = hinglish_hits / len(tokens)

    best_other: tuple[str, int] = ("", 0)
    for code, markers in _ROMAN_MARKERS.items():
        hits = len(token_set & markers)
        if hits > best_other[1]:
            best_other = (code, hits)

    if best_other[1] >= 2 and best_other[1] >= hinglish_hits:
        return LanguageResult(best_other[0], 0.65, profile)

    if hinglish_hits >= 2 or hinglish_ratio >= 0.25:
        return LanguageResult("hi-Latn", min(0.95, 0.55 + hinglish_ratio), profile)
    if hinglish_hits == 1 and len(tokens) <= 4:
        return LanguageResult("hi-Latn", 0.55, profile)

    return LanguageResult("en", min(0.9, 0.55 + (1 - hinglish_ratio) * 0.3), profile)


DISPLAY_NAMES: dict[str, str] = {
    "en": "English",
    "hi": "Hindi",
    "hi-Latn": "Hinglish",
    "bn": "Bengali",
    "bn-Latn": "Bengali (Latin)",
    "ta": "Tamil",
    "ta-Latn": "Tamil (Latin)",
    "te": "Telugu",
    "te-Latn": "Telugu (Latin)",
    "kn": "Kannada",
    "kn-Latn": "Kannada (Latin)",
    "ml": "Malayalam",
    "ml-Latn": "Malayalam (Latin)",
    "gu": "Gujarati",
    "pa": "Punjabi",
    "or": "Odia",
    "ur": "Urdu",
    "mixed": "Mixed",
    "und": "Undetermined",
}


def display_name(code: str | None) -> str:
    if not code:
        return "Unknown"
    return DISPLAY_NAMES.get(code, code)
