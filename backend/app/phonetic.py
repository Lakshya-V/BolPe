"""Deterministic transliteration and phonetic keys for matching spoken customer names.

Speech-to-text may write the same name as "कार्तिक", "Kartik" or "Karthik". Matching
compares phonetic keys instead of raw spellings:

    transliterate("कार्तिक रमन") -> "kaartik raman"
    key("कार्तिक") == key("Kartik") == key("Karthik") == "kartik"

No I/O, no network, no dependencies: it runs the same in MOCK_MODE and live mode.
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

MIN_FUZZY_RATIO = 0.80

# ---------------------------------------------------------------- Devanagari

_DEV_VOWELS = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ऋ": "ri", "ए": "e", "ऐ": "ai",
    "ओ": "o", "औ": "au", "ऑ": "o", "ऍ": "e",
}
_DEV_SIGNS = {  # dependent vowel signs (matras)
    "ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "ृ": "ri", "े": "e", "ै": "ai", "ो": "o",
    "ौ": "au", "ॉ": "o", "ॅ": "e",
}
_DEV_CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh",
    "ञ": "n", "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d",
    "ध": "dh", "न": "n", "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r",
    "ल": "l", "ळ": "l", "व": "v", "श": "sh", "ष": "sh", "स": "s", "ह": "h",
}
_DEV_NUKTA = {"ज": "z", "फ": "f", "ड": "r", "ढ": "rh", "क": "k", "ख": "kh", "ग": "g", "य": "y"}
_DEV_VIRAMA, _DEV_NUKTA_SIGN = "्", "़"
_DEV_NASAL = {"ं": "n", "ँ": "n"}
_DEV_VISARGA = "ः"

# ---------------------------------------------------------------- Tamil

_TA_VOWELS = {
    "அ": "a", "ஆ": "aa", "இ": "i", "ஈ": "ee", "உ": "u", "ஊ": "oo", "எ": "e", "ஏ": "e", "ஐ": "ai",
    "ஒ": "o", "ஓ": "o", "ஔ": "au",
}
_TA_SIGNS = {
    "ா": "aa", "ி": "i", "ீ": "ee", "ு": "u", "ூ": "oo", "ெ": "e", "ே": "e", "ை": "ai", "ொ": "o",
    "ோ": "o", "ௌ": "au",
}
_TA_CONSONANTS = {
    "க": "k", "ங": "n", "ச": "ch", "ஞ": "n", "ட": "t", "ண": "n", "த": "t", "ந": "n", "ப": "p",
    "ம": "m", "ய": "y", "ர": "r", "ல": "l", "வ": "v", "ழ": "l", "ள": "l", "ற": "r", "ன": "n",
    "ஜ": "j", "ஷ": "sh", "ஸ": "s", "ஹ": "h",
}
_TA_PULLI = "்"

_CONSONANTS = {**_DEV_CONSONANTS, **_TA_CONSONANTS}
_SIGNS = {**_DEV_SIGNS, **_TA_SIGNS}
_VOWELS = {**_DEV_VOWELS, **_TA_VOWELS}
_VIRAMAS = {_DEV_VIRAMA, _TA_PULLI}


def _transliterate_word(word: str) -> str:
    out: list[str] = []
    pending_a = False  # a consonant's inherent "a", dropped by a vowel sign or virama
    devanagari_word = False
    i = 0
    while i < len(word):
        ch = word[i]
        if ch in _CONSONANTS:
            if pending_a:
                out.append("a")
            roman = _CONSONANTS[ch]
            if i + 1 < len(word) and word[i + 1] == _DEV_NUKTA_SIGN:
                roman = _DEV_NUKTA.get(ch, roman)
                i += 1
            devanagari_word = devanagari_word or ch in _DEV_CONSONANTS
            out.append(roman)
            pending_a = True
        elif ch in _SIGNS:
            out.append(_SIGNS[ch])
            pending_a = False
        elif ch in _VIRAMAS:
            pending_a = False
        elif ch in _VOWELS:
            if pending_a:
                out.append("a")
            out.append(_VOWELS[ch])
            pending_a = False
        elif ch in _DEV_NASAL or ch == _DEV_VISARGA:
            if pending_a:
                out.append("a")
            out.append(_DEV_NASAL.get(ch, "h"))
            pending_a = False
        elif ch.isascii():
            if pending_a:
                out.append("a")
            out.append(ch)
            pending_a = False
        # anything else (zero-width joiners, other marks) is dropped
        i += 1
    if pending_a and (not devanagari_word or len(out) == 1):
        out.append("a")  # Hindi drops a word's final inherent "a" ("रमन" -> "raman"); Tamil and 1-letter words keep it
    return "".join(out)


def transliterate(text: str) -> str:
    """Devanagari / Tamil script -> lowercase ASCII Latin; Latin text passes through lowercased."""
    text = unicodedata.normalize("NFC", text or "")
    words = re.split(r"(\s+)", text)
    return "".join(_transliterate_word(w) if w and not w.isspace() else w for w in words).lower()


# ---------------------------------------------------------------- phonetic keys

_DIGRAPHS = (
    ("chh", "ch"), ("ck", "k"), ("kh", "k"), ("th", "t"), ("ph", "f"), ("bh", "b"), ("dh", "d"),
    ("gh", "g"), ("jh", "j"), ("aa", "a"), ("ee", "i"), ("oo", "u"), ("q", "k"), ("x", "ks"), ("w", "v"),
)


def key(word: str) -> str:
    """One spelling-independent key per word: "Karthik", "Kartik", "कार्तिक" -> "kartik"."""
    value = re.sub(r"[^a-z]", "", transliterate(word))
    for old, new in _DIGRAPHS:
        value = value.replace(old, new)
    value = re.sub(r"nh$", "ng", value)  # "सिंह" (sinh) is spelled "Singh"
    return re.sub(r"(.)\1+", r"\1", value)  # "tt" -> "t", "nn" -> "n"


def _skeleton(value: str) -> str:
    return re.sub(r"[aeiou]", "", value)


def same_name(a: str, b: str) -> bool:
    """True when two words are the same name, allowing spelling and vowel differences.

    Equal keys always match. Otherwise the keys must be at least 4 letters, at least
    MIN_FUZZY_RATIO similar, AND share every consonant in order. That last rule lets
    "Sunita" / "Suneetha" / "Verma" / "Varma" match but keeps different people apart:
    "Ramesh" / "Rakesh" are 83% similar yet never match.
    """
    ka, kb = key(a), key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    return (min(len(ka), len(kb)) >= 4 and _skeleton(ka) == _skeleton(kb)
            and SequenceMatcher(None, ka, kb).ratio() >= MIN_FUZZY_RATIO)
