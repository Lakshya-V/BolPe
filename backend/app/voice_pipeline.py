"""BolPe voice pipeline.

* `parse_utterance` is a pure, deterministic Hinglish / Hindi / Tamil parser (MOCK_MODE and
  the first pass in live mode). All quantity and money math happens here in Python.
* `transcribe`, `llm_route`, `synthesize` are Sarvam (or OpenAI LLM) hooks. Each call is capped
  (UPSTREAM_TIMEOUT_SECONDS; TTS_TIMEOUT_SECONDS for speech) and returns None on any failure so
  callers fall back to the parser, browser speech or text input. They never run when
  MOCK_MODE=true or keys are blank. `app.intent_router` decides how far to trust the LLM.
* Nothing here logs transcripts, audio, or keys.
"""

from __future__ import annotations

import json
import logging
import re
import struct
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

import httpx

from app import api_usage, config, limits, phonetic, voice_commands
from app import metrics as metrics_module
from app.money import to_milli, to_paise

log = logging.getLogger("bolpe.voice")

RETRY_PROMPT = "Awaaz saaf nahi aayi, dobara boliye"
# Sarvam refused or failed the transcription (no credits, bad key, outage): not the speaker's fault.
STT_ERROR_PROMPT = "Live voice service abhi kaam nahi kar rahi. Text likhiye ya preset chip use karein."
CONFIRM_PROMPT = "Confirm karein?"
LEDGER_INTENTS = frozenset({"credit_sale", "payment_received", "mixed_entry", "cash_sale"})
COMMAND_INTENTS = frozenset(
    {"navigate", "set_voice", "change_ui_language", "add_customer", "export_csv", "pin_change_blocked"})
STOCK_INTENTS = frozenset({"stock_add", "stock_set", "stock_untrack", "low_stock_query", "stock_unclear"})
INTENTS = (
    "credit_sale", "payment_received", "mixed_entry", "cash_sale", "balance_query", "summary_query",
    "send_reminder", "undo", "confirm", "cancel", "navigate", "set_voice", "export_csv",
    "pin_change_blocked", "stock_add", "stock_set", "stock_untrack", "low_stock_query",
    "stock_unclear", "broadcast_offer", "change_ui_language", "add_customer", "unknown",
)
# Female / male Sarvam speakers (valid for bulbul:v3)
TTS_SPEAKERS = {"female": "priya", "male": "shubh"}

# One tap-to-try utterance per feature, grouped for the Home demo drawer.
DEMO_PRESETS = [
    {"id": "simple_udhaar", "category": "Udhaar", "label": "Simple udhaar", "language": "hi-IN",
     "confidence": 0.94, "text": "Ramesh Gupta ka 20 rupaye udhaar likho"},
    {"id": "item_udhaar", "category": "Udhaar", "label": "Item udhaar", "language": "hi-IN",
     "confidence": 0.94, "text": "Karthik ko 2 kilo cheeni udhaar do"},
    {"id": "correction", "category": "Udhaar", "label": "Beech mein sudhaar", "language": "hi-IN",
     "confidence": 0.94, "text": "Ramesh Gupta ko 2 kilo cheeni, nahi, 5 kilo kar do"},
    {"id": "duplicate_name", "category": "Udhaar", "label": "Do Ramesh", "language": "hi-IN",
     "confidence": 0.94, "text": "Ramesh ko 100 rupaye udhaar"},
    {"id": "new_customer", "category": "Udhaar", "label": "Naya customer", "language": "hi-IN",
     "confidence": 0.94, "text": "Suresh ko 2 kilo cheeni udhaar do"},
    {"id": "cash_sale", "category": "Cash & Jama", "label": "Cash sale", "language": "hi-IN",
     "confidence": 0.94, "text": "Cash mein 3 litre doodh bika"},
    {"id": "payment", "category": "Cash & Jama", "label": "Payment (jama)", "language": "hi-IN",
     "confidence": 0.94, "text": "Ramesh Gupta ne 500 jama kiye"},
    {"id": "advance", "category": "Cash & Jama", "label": "Advance", "language": "hi-IN",
     "confidence": 0.94, "text": "Ramesh Gupta ne 5000 jama kiye"},
    {"id": "stock_add", "category": "Stock", "label": "Stock jodiye", "language": "hi-IN",
     "confidence": 0.94, "text": "20 kilo cheeni stock mein add karo"},
    {"id": "low_stock", "category": "Stock", "label": "Kam stock", "language": "hi-IN",
     "confidence": 0.94, "text": "Kya khatam hone wala hai?"},
    {"id": "item_offer", "category": "Offers & Reminders", "label": "Item discount", "language": "hi-IN",
     "confidence": 0.94, "text": "Cheeni par 10% discount offer sabko bhejo"},
    {"id": "reminder", "category": "Offers & Reminders", "label": "WhatsApp reminder", "language": "hi-IN",
     "confidence": 0.94, "text": "Ramesh Gupta ko reminder bhejo"},
    {"id": "summary_query", "category": "Q&A", "label": "Aaj ka hisaab", "language": "hi-IN",
     "confidence": 0.94, "text": "Aaj ka hisaab kya hai?"},
]

# ---------------------------------------------------------------- vocabulary

_NATIVE = {
    # Hindi (Devanagari)
    "चीनी": "cheeni", "शक्कर": "cheeni", "आटा": "atta", "तूर": "toor", "अरहर": "arhar", "दाल": "dal",
    "दूध": "doodh", "तेल": "tel", "किलो": "kilo", "ग्राम": "gram", "लीटर": "litre",
    "रुपये": "rupaye", "रुपए": "rupaye", "रुपया": "rupaye", "नहीं": "nahi", "नही": "nahi", "और": "aur",
    "काट": "kaat", "काटो": "kaato", "लो": "lo", "कर": "kar", "करो": "karo", "दो": "do", "एक": "ek",
    "तीन": "teen", "चार": "char", "पांच": "paanch", "पाँच": "paanch", "छह": "chhe", "सात": "saat",
    "आठ": "aath", "नौ": "nau", "दस": "das", "बीस": "bees", "पचास": "pachaas", "सौ": "sau",
    "हज़ार": "hazaar", "हजार": "hazaar", "आधा": "aadha", "पाव": "paav", "डेढ़": "dedh", "डेढ": "dedh",
    "ढाई": "dhai", "सवा": "sawa", "पौने": "paune", "को": "ko", "के": "ke", "का": "ka", "की": "ki",
    "ने": "ne", "से": "se", "खाते": "khate", "खाता": "khata", "में": "mein", "लिख": "likh",
    "लिखो": "likho", "उधार": "udhaar", "जमा": "jama", "दिए": "diye", "दिये": "diye", "दिया": "diya",
    "मिले": "mile", "मिला": "mila", "बाकी": "baaki", "बाक़ी": "baaki", "कितना": "kitna",
    "कितने": "kitne", "हाँ": "haan", "हां": "haan", "ठीक": "theek", "है": "hai", "वापस": "wapas",
    "रद्द": "cancel", "वाले": "wale", "वाला": "wala", "भेजो": "bhejo", "याद": "yaad", "आज": "aaj",
    "बिक्री": "bikri", "गलत": "galat", "पिछला": "pichla", "रमेश": "ramesh", "गुप्ता": "gupta",
    "यादव": "yadav", "सुनीता": "sunita", "प्रिया": "priya", "गीता": "geeta",
    # Tamil
    "சர்க்கரை": "cheeni", "சக்கரை": "cheeni", "கிலோ": "kilo", "கிராம்": "gram", "லிட்டர்": "litre",
    "ரூபாய்": "rupaye", "ரூபா": "rupaye", "பால்": "doodh", "பருப்பு": "dal", "துவரம்": "toor",
    "மாவு": "atta", "கோதுமை": "atta", "எண்ணெய்": "tel", "இல்லை": "nahi", "இல்ல": "nahi",
    "வேண்டாம்": "vendam", "ஒன்று": "onnu", "ஒரு": "onnu", "இரண்டு": "rendu", "ரெண்டு": "rendu",
    "மூன்று": "moonu", "மூணு": "moonu", "நான்கு": "naalu", "நாலு": "naalu", "ஐந்து": "anju",
    "அஞ்சு": "anju", "பத்து": "pathu", "நூறு": "nooru", "ஆயிரம்": "aayiram", "இருநூறு": "200",
    "முன்னூறு": "300", "நானூறு": "400", "ஐநூறு": "500", "ஐந்நூறு": "500", "அரை": "arai",
    "கால்": "kaal", "ஒன்றரை": "onnarai", "இரண்டரை": "rendarai", "கொடுத்தார்": "koduthar",
    "கொடுத்தாங்க": "koduthar", "குடுத்தாரு": "koduthar", "வரவு": "jama", "கடன்": "udhaar",
    "எழுது": "likh", "எழுதுங்க": "likh", "பாக்கி": "baaki", "எவ்வளவு": "kitna", "ஆமா": "haan",
    "ஆமாம்": "haan", "ஆம்": "aam", "சரி": "seri", "மற்றும்": "aur", "அப்புறம்": "aur", "ரமேஷ்": "ramesh",
    "கார்த்திக்": "karthik", "குப்தா": "gupta", "யாதவ்": "yadav", "லட்சுமி": "lakshmi",
    # Cash sales, app commands, and spoken yes / no
    "कैश": "cash", "नकद": "cash", "नक़द": "cash", "बिकी": "biki", "बिका": "bika", "बेचा": "becha",
    "ரொக்கம்": "cash", "होम": "home", "कस्टमर": "customers", "कस्टमर्स": "customers",
    "ग्राहक": "customers", "एनालिटिक्स": "analytics", "सेटिंग": "settings", "सेटिंग्स": "settings",
    "दिखाओ": "dikhao", "खोलो": "kholo", "वॉइस": "voice", "आवाज़": "awaaz", "आवाज": "awaaz",
    "महिला": "female", "पुरुष": "male", "फीमेल": "female", "मेल": "male", "लगाओ": "lagao",
    "चुनो": "chuno", "बोलो": "bolo", "इंग्लिश": "english", "अंग्रेज़ी": "english", "हिंदी": "hindi",
    "हिन्दी": "hindi", "तमिल": "tamil", "सीएसवी": "csv", "एक्सपोर्ट": "export", "पिन": "pin",
    "बदलो": "badlo", "यस": "yes", "येस": "yes", "एस": "yes", "ओके": "ok", "कैंसल": "cancel", "कैंसिल": "cancel",
    "मत": "mat", "जी": "ji",
    # Stock and offers
    "चावल": "chawal", "அரிசி": "arisi", "स्टॉक": "stock", "स्टाक": "stock", "ஸ்டாக்": "stock",
    "खत्म": "khatam", "ख़त्म": "khatam", "खतम": "khatam", "होने": "hone", "क्या": "kya",
    "जोड़ो": "jodo", "ऑफर": "offer", "ऑफ़र": "offer", "छूट": "chhoot", "सबको": "sabko",
    "बनाओ": "banao", "दिवाली": "diwali", "दीवाली": "diwali", "होली": "holi", "प्रतिशत": "percent",
    "सेट": "set", "ऐड": "add", "एड": "add", "पर": "par", "ऑफ": "off", "डिस्काउंट": "discount",
    # Screen language and new customers
    "स्क्रीन": "screen", "डिस्प्ले": "display", "ऐप": "app", "एप": "app", "भाषा": "bhasha",
    "हिंग्लिश": "hinglish", "करें": "karo", "नया": "naya", "जोड़ें": "jodo", "ஸ்கிரீன்": "screen",
    "திரை": "screen", "ஆப்": "app", "மொழி": "bhasha", "தமிழ்": "tamil", "ஆங்கிலம்": "english",
    "இந்தி": "hindi", "காட்டு": "dikhao", "மாற்று": "badlo",
}
_LEXICON = {unicodedata.normalize("NFC", k): v for k, v in _NATIVE.items()}
_STEMS = sorted((k for k in _LEXICON if len(k) >= 3), key=len, reverse=True)
_NATIVE_DIGITS = str.maketrans("०१२३४५६७८९௦௧௨௩௪௫௬௭௮௯", "01234567890123456789")

_NUMBER_WORDS = {
    "ek": 1, "one": 1, "onnu": 1, "do": 2, "two": 2, "rendu": 2, "teen": 3, "three": 3, "moonu": 3,
    "char": 4, "chaar": 4, "four": 4, "naalu": 4, "paanch": 5, "panch": 5, "five": 5, "anju": 5,
    "chhe": 6, "chhah": 6, "six": 6, "aaru": 6, "saat": 7, "seven": 7, "ezhu": 7, "aath": 8,
    "eight": 8, "ettu": 8, "nau": 9, "nine": 9, "ombodhu": 9, "das": 10, "ten": 10, "pathu": 10,
    "gyarah": 11, "barah": 12, "pandrah": 15, "bees": 20, "twenty": 20, "pachees": 25, "tees": 30,
    "thirty": 30, "chalees": 40, "chalis": 40, "forty": 40, "pachaas": 50, "pachas": 50, "fifty": 50,
    "sattar": 70, "assi": 80, "nabbe": 90,
}
_AMBIGUOUS_NUMBER_WORDS = {"do", "ek"}  # "kar do" / "ek baat": numeric only before a unit, rupees, or item
_MULTIPLIERS = {"sau": 100, "hundred": 100, "nooru": 100, "hazaar": 1000, "hazar": 1000,
                "thousand": 1000, "aayiram": 1000}
_FRACTIONS = {
    "aadha": "0.5", "adha": "0.5", "aada": "0.5", "aadhi": "0.5", "half": "0.5", "arai": "0.5",
    "paav": "0.25", "pav": "0.25", "pau": "0.25", "quarter": "0.25", "kaal": "0.25",
    "dedh": "1.5", "dedha": "1.5", "dhed": "1.5", "onnarai": "1.5",
    "dhai": "2.5", "dhaai": "2.5", "adhai": "2.5", "rendarai": "2.5",
}
_UNITS = {  # spoken unit -> (base unit, factor into base)
    "kilo": ("kg", Decimal(1)), "kg": ("kg", Decimal(1)), "kgs": ("kg", Decimal(1)), "kilogram": ("kg", Decimal(1)),
    "gram": ("kg", Decimal("0.001")), "grams": ("kg", Decimal("0.001")), "gm": ("kg", Decimal("0.001")),
    "gms": ("kg", Decimal("0.001")), "g": ("kg", Decimal("0.001")),
    "litre": ("l", Decimal(1)), "liter": ("l", Decimal(1)), "ltr": ("l", Decimal(1)), "lit": ("l", Decimal(1)),
    "l": ("l", Decimal(1)), "ml": ("l", Decimal("0.001")),
    "packet": ("pc", Decimal(1)), "pkt": ("pc", Decimal(1)), "piece": ("pc", Decimal(1)), "pc": ("pc", Decimal(1)),
}
_CURRENCY = {"rupaye", "rupay", "rupaiye", "rupaiya", "rupiya", "rupya", "rupees", "rupee", "rs", "inr", "₹"}
_CURRENCY_PREFIX = {"₹", "rs", "inr"}
_AMOUNT_SUFFIX = {"ka", "ki", "ke"}
_SEPARATORS = {",", "aur", "and", "phir", "fir", "plus"}
_CORRECTION = {"nahi", "nahin", "nai", "illa", "matlab", "sorry", "actually", "no"}
_PAYMENT_CUES = {"jama", "kaat", "kaato", "kato", "katlo", "kaatlo", "mile", "mila", "mili", "payment",
                 "paid", "vasool", "vasooli", "wapas", "received", "koduthar"}
_SALE_CUES = {"likh", "likho", "likhna", "likhdo", "udhaar", "udhar", "udhari", "liya", "liye", "li",
              "le", "kadan", "becha", "bech"}
_GIVE = {"diye", "diya", "di", "de"}  # payment with "ne"/"se", sale with "ko"
_UNDO = {"undo", "galti", "galat", "pichla", "pichli", "hatao", "hata", "mitao"}
_CANCEL = {"cancel", "rehne", "mat", "vendam", "chhodo", "chodo"}
_CANCEL_ALONE = {"nahi", "nahin", "no", "illa"}
_CONFIRM = {"haan", "ha", "han", "haa", "haanji", "confirm", "theek", "thik", "sahi", "yes", "ok",
            "okay", "aamaa", "aama", "aam", "seri", "pakka", "done"}
_CONFIRM_FILLER = {"ji", "hai", "karo", "kar", "do", "kardo", "bilkul", "save", "likh", "likho", "please"}
_REMINDER = {"reminder", "remind", "yaad", "whatsapp", "message", "msg"}
_BALANCE = {"baaki", "baki", "balance", "hisaab", "hisab", "bakaya", "kitna", "kitne", "kitni"}
_SUMMARY = {"aaj", "bikri", "sale", "sales", "summary", "kul", "total", "hafte", "hafta", "mahine",
            "kamai", "margin", "sabse", "dhanda", "restock", "stock", "suggestion", "sujhav", "salah",
            "bikta", "bikti", "bikte", "bika", "item", "pichle", "pichhle", "week", "month", "mahina",
            "munafa", "profit", "overdue", "today"}
# Business Q&A focus words
_PERIOD_WEEK = {"hafte", "hafta", "week", "saptah"}
_PERIOD_MONTH = {"mahine", "mahina", "month"}
_TOPIC_WORDS = {
    "sales": {"bikri", "sale", "sales", "kamai", "dhanda", "hisaab", "hisab", "summary"},
    "margin": {"margin", "munafa", "profit"},
    "top_item": {"sabse", "bikta", "bikti", "bikte", "bika", "item"},
    "restock": {"restock", "stock", "suggestion", "sujhav", "salah", "mangana", "mangaun"},
    "outstanding": {"kul", "total", "baaki", "baki", "bakaya", "overdue", "udhaar", "udhar", "hisaab", "hisab"},
}
_TAG_SUFFIX = {"wale", "wala", "waale", "waala", "wali"}
# Cash sales
_CASH = {"cash", "nakad", "naqad", "nagad"}
_SOLD = {"biki", "bika", "bike", "bikri", "becha", "beche", "bechi", "sold", "sale", "sales", "sell"}
_QUESTION = {"kitna", "kitne", "kitni", "kaunsa", "kaunsi", "kya", "how", "what", "which"}
_UDHAAR = {"udhaar", "udhar", "udhari", "khata", "khate", "khaata", "khaate", "kadan", "credit"}
_PARTY_PARTICLES = {"ko", "ne", "se"}
_FILLERS = {"ko", "ke", "ka", "ki", "ne", "se", "ji", "khate", "khata", "khaate", "khaata", "mein", "me",
            "main", "bhai", "bhaiya", "saab", "sahab", "didi", "aunty", "uncle", "abhi", "kar", "karo",
            "kardo", "lo", "dena", "hai", "ho", "saman", "samaan", "maal", "naam", "pe", "par", "please",
            "jodo", "add", "naya", "nayi", "bhi", "toh", "to", "the", "a", "of", "for", "__house__",
            "__tag__", "kiye", "kiya", "gaya", "gayi", "bhejo", "bhej", "dijiye", "do"}
_VOCAB = (set(_NUMBER_WORDS) | set(_MULTIPLIERS) | set(_FRACTIONS) | set(_UNITS) | _CURRENCY | _SEPARATORS
          | _CORRECTION | _PAYMENT_CUES | _SALE_CUES | _GIVE | _UNDO | _CANCEL | _CONFIRM | _REMINDER
          | _BALANCE | _SUMMARY | _TAG_SUFFIX | _FILLERS | _CASH | _SOLD | _UDHAAR
          | voice_commands.COMMAND_VOCAB | {"sawa", "paune"})
_GENERIC_HOUSE = re.compile(r"(?<![a-z0-9])[a-z]{1,2}\s*-\s*\d{1,4}(?!\d)")
_NUMERIC = {"qty", "amt", "bare"}


# ---------------------------------------------------------------- data shapes

@dataclass
class _Atom:
    kind: str  # qty | amt | bare | item | word
    value: Decimal | None = None
    item_id: int | None = None
    word: str = ""


@dataclass
class _Line:
    entry_type: str | None
    item_id: int | None = None
    quantity: Decimal | None = None
    amount: Decimal | None = None
    bare: Decimal | None = None


@dataclass
class ParseResult:
    intent: str
    confidence: float
    lines: list[dict] = field(default_factory=list)
    customer_ids: list[int] = field(default_factory=list)
    new_customer_name: str | None = None
    focus: dict | None = None  # summary_query: {"period": ..., "topics": [...]}
    command: dict | None = None  # navigate / set_voice payload


# ---------------------------------------------------------------- normalisation

def _normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFC", text).translate(_NATIVE_DIGITS).lower()
    text = text.replace("₹", " ₹ ")
    text = re.sub(r"[,;।|]", " , ", text)
    text = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", text)
    return re.sub(r"[!?\"'()\[\]{}:…]", " ", text)


def _tokenize(text: str) -> list[str]:
    text = text.replace("-", " ").replace("/", " ")
    text = re.sub(r"(?<=\d)(?=[^\d\s.,])|(?<=[^\d\s.,₹])(?=\d)", " ", text)
    tokens: list[str] = []
    for raw in text.split():
        if raw in _LEXICON:
            tokens.extend(_LEXICON[raw].split())
        elif raw.isascii():
            tokens.append(raw)
        else:
            stem = next((s for s in _STEMS if raw.startswith(s)), None)
            if stem:
                tokens.extend(_LEXICON[stem].split())
                if raw.endswith("க்கு"):  # Tamil dative "to"
                    tokens.append("ko")
            else:
                tokens.append(raw)
    return tokens


def romanize(text: str) -> list[str]:
    """Map Devanagari/Tamil words to the romanized lexicon (used for customer search)."""
    return _tokenize(_normalize_text(text or ""))


def confirm_reply(text: str) -> str:
    """Classify a spoken answer to the confirmation pop-up: confirm / cancel / unclear."""
    return voice_commands.classify_reply(romanize(text))


_ORDINALS = {"pehla": 0, "pehle": 0, "pahla": 0, "first": 0, "dusra": 1, "doosra": 1, "dusre": 1, "second": 1,
             "teesra": 2, "tisra": 2, "third": 2}


def choose_customer(text: str, options: list[dict]) -> dict:
    """Match a spoken choice to exactly one of the offered customers, in the order shown.

    Anything ambiguous or negated is "unclear", so the pop-up keeps waiting.
    """
    tokens = romanize(text)
    present = set(tokens) - {","}
    normalized = _normalize_text(text)

    def words(customer: dict) -> set[str]:
        return set(_name_tokens(customer["name"])) | set(_name_tokens(customer.get("tag") or ""))

    shared = set.intersection(*(words(c) for c in options)) if len(options) > 1 else set()
    hits = [
        customer for customer in options
        if (present & (words(customer) - shared))
        or ((pattern := _house_pattern(customer.get("house"))) and pattern.search(normalized))
    ]
    if not hits:
        positions = {_ORDINALS[t] for t in present if t in _ORDINALS}
        if len(positions) == 1 and (position := positions.pop()) < len(options):
            hits = [options[position]]
    negated = bool(present & voice_commands.NEGATIONS)
    if len(hits) == 1 and not negated:
        return {"decision": "chosen", "customer_id": hits[0]["id"]}
    if not hits and voice_commands.classify_reply(tokens) == "cancel":
        return {"decision": "cancel", "customer_id": None}
    return {"decision": "unclear", "customer_id": None}


def _house_pattern(house: str | None) -> re.Pattern | None:
    if not house:
        return None
    match = re.fullmatch(r"\s*([a-z]{1,3})\s*[-/ ]?\s*(\d{1,4})\s*", house.lower())
    if not match:
        return None
    return re.compile(rf"(?<![a-z0-9]){match.group(1)}\s*-?\s*{match.group(2)}(?!\d)")


def _is_number(token: str) -> bool:
    try:
        Decimal(token)
    except InvalidOperation:
        return False
    return token[0].isdigit()


def _name_like(token: str) -> bool:
    return len(token) >= 2 and all(unicodedata.category(ch)[0] in "LM" for ch in token)


# ---------------------------------------------------------------- number reading

def _read_number(tokens: list[str], i: int, ok_after) -> tuple[Decimal | None, int]:
    """Read a number starting at tokens[i]; return (value, next index) or (None, i)."""
    n = len(tokens)
    token = tokens[i]
    if _is_number(token):
        value, j = Decimal(token), i + 1
        if j < n and tokens[j] in _MULTIPLIERS:
            value, j = value * _MULTIPLIERS[tokens[j]], j + 1
        return value, j
    if token in ("sawa", "paune"):
        delta = Decimal("0.25") if token == "sawa" else Decimal("-0.25")
        if i + 1 < n:
            inner, j = _read_number(tokens, i + 1, ok_after)
            if inner is not None:
                return inner + delta, j
        return (Decimal("1.25"), i + 1) if token == "sawa" else (None, i)
    if token in _FRACTIONS:
        value, j = Decimal(_FRACTIONS[token]), i + 1
        if j < n and tokens[j] in _MULTIPLIERS:  # dedh sau = 150
            value, j = value * _MULTIPLIERS[tokens[j]], j + 1
        return value, j
    if token in _NUMBER_WORDS or token in _MULTIPLIERS:
        total = current = 0
        words: list[str] = []
        j = i
        while j < n and (tokens[j] in _NUMBER_WORDS or tokens[j] in _MULTIPLIERS):
            word = tokens[j]
            if word in _NUMBER_WORDS:
                current += _NUMBER_WORDS[word]
            else:
                current = (current or 1) * _MULTIPLIERS[word]
                if _MULTIPLIERS[word] >= 1000:
                    total, current = total + current, 0
            words.append(word)
            j += 1
        if len(words) == 1 and words[0] in _AMBIGUOUS_NUMBER_WORDS and not ok_after(j):
            return None, i
        return Decimal(total + current), j
    return None, i


def _atoms(seg: list[str], alias_map: dict[str, int]) -> list[_Atom]:
    atoms: list[_Atom] = []
    n = len(seg)

    def ok_after(j: int) -> bool:
        return j < n and (seg[j] in _UNITS or seg[j] in _CURRENCY or seg[j] in _MULTIPLIERS or seg[j] in alias_map)

    currency_prefix = False
    i = 0
    while i < n:
        token = seg[i]
        if token in _CURRENCY_PREFIX and i + 1 < n and (_is_number(seg[i + 1]) or seg[i + 1] in _NUMBER_WORDS):
            currency_prefix, i = True, i + 1
            continue
        value, j = _read_number(seg, i, ok_after)
        if value is not None:
            after = seg[j] if j < n else None
            if after in _UNITS:
                _, factor = _UNITS[after]
                atoms.append(_Atom("qty", value * factor))
                j += 1
            elif after in _CURRENCY or after in _AMOUNT_SUFFIX or currency_prefix:
                atoms.append(_Atom("amt", value))
                if after in _CURRENCY or after in _AMOUNT_SUFFIX:
                    j += 1
            else:
                atoms.append(_Atom("bare", value))
            currency_prefix, i = False, j
            continue
        item_id = alias_map.get(token)
        if item_id is not None and not (i + 1 < n and seg[i + 1] in _TAG_SUFFIX):
            atoms.append(_Atom("item", item_id=item_id))
        else:
            atoms.append(_Atom("word", word=token))
        i += 1
    return atoms


def _attach(line: _Line, atom: _Atom, seg_payment: bool) -> bool:
    if atom.kind == "qty":
        if line.quantity is None and line.bare is None:
            line.quantity = atom.value
            return True
        return False
    if atom.kind == "amt":
        if line.amount is None and not seg_payment:
            line.amount = atom.value
            return True
        return False
    if line.quantity is None and line.bare is None:
        line.bare = atom.value
        return True
    if line.amount is None and not seg_payment:
        line.amount = atom.value
        return True
    return False


def _segment_lines(atoms: list[_Atom], seg_payment: bool) -> tuple[list[_Line], list[_Atom]]:
    """Pair quantities/amounts with items. Supports '2 kilo cheeni' and 'cheeni 2 kilo' styles."""
    numeric_idx = [k for k, a in enumerate(atoms) if a.kind in _NUMERIC]
    item_idx = [k for k, a in enumerate(atoms) if a.kind == "item"]
    prefix = bool(numeric_idx and item_idx and numeric_idx[0] < item_idx[0])
    lines: list[_Line] = []
    loose: list[_Atom] = []
    pending: list[_Atom] = []
    nums_since_item = 0
    for atom in atoms:
        if atom.kind == "item":
            if lines and lines[-1].item_id == atom.item_id and nums_since_item == 0 and not pending:
                continue  # "toor dal", "sunflower oil"
            line = _Line("credit_sale", item_id=atom.item_id)
            for p in pending:
                if not _attach(line, p, seg_payment):
                    loose.append(p)
            pending = []
            lines.append(line)
            nums_since_item = 0
        elif atom.kind in _NUMERIC:
            nums_since_item += 1
            if prefix:
                pending.append(atom)
            elif lines:
                if not _attach(lines[-1], atom, seg_payment):
                    loose.append(atom)
            else:
                loose.append(atom)
    for p in pending:
        if not (lines and _attach(lines[-1], p, seg_payment)):
            loose.append(p)
    return lines, loose


def _split_segments(tokens: list[str]) -> list[tuple[list[str], bool]]:
    """Split on separators; a segment right after 'nahi'/'matlab' is a correction."""
    segments: list[tuple[list[str], bool]] = []
    current: list[str] = []
    correction = pending_correction = False
    for token in tokens:
        if token in _SEPARATORS or token in _CORRECTION:
            if current:
                segments.append((current, correction))
            current = []
            if token in _CORRECTION:
                pending_correction = True
            continue
        if not current:
            correction, pending_correction = pending_correction, False
        current.append(token)
    if current:
        segments.append((current, correction))
    return segments


# ---------------------------------------------------------------- customers

def _name_tokens(name: str) -> list[str]:
    # Split on anything that is not a letter, digit or combining mark. Python's \w excludes
    # Devanagari / Tamil vowel signs and viramas, so "महेश" would otherwise break into "मह" + "श".
    text = unicodedata.normalize("NFC", name).lower()
    cleaned = "".join(ch if unicodedata.category(ch)[0] in "LMN" else " " for ch in text)
    return cleaned.split()


def _match_customers(tokens: list[str], house_hits: set[int], tag_hits: set[int], customers: list[dict]) -> list[int]:
    """Customers named in the speech: every name word heard (strong), else the first name or a
    longer later name word (weak).

    A name word is "heard" when a token is spelled the same, or, for spoken words that are not
    app vocabulary, when it sounds the same in any script (`phonetic.same_name`): "कार्तिक",
    "Kartik" and "Karthik" all find "Karthik Raman", and a customer saved in Devanagari is
    found from Latin speech too."""
    present = set(tokens)
    spoken = [t for t in present if t not in _VOCAB and _name_like(t)]

    def heard(part: str) -> bool:
        return part in present or any(phonetic.same_name(part, t) for t in spoken)

    strong: list[int] = []
    weak: list[int] = []
    for customer in customers:
        parts = _name_tokens(customer["name"])
        if not parts:
            continue
        if customer["id"] in house_hits or customer["id"] in tag_hits or all(heard(p) for p in parts):
            strong.append(customer["id"])
        elif heard(parts[0]) or any(heard(p) for p in parts[1:] if len(p) >= 4):
            weak.append(customer["id"])
    return strong or weak


def _name_candidate(tokens: list[str], alias_map: dict[str, int]) -> str | None:
    """First run of unknown name-like words before any number/item, e.g. 'Mahesh ko ...'."""
    run: list[str] = []
    for token in tokens:
        stop = (token in _SEPARATORS or _is_number(token) or token in _NUMBER_WORDS
                or token in _FRACTIONS or token in alias_map)
        if stop:
            break
        if token not in _VOCAB and _name_like(token):
            run.append(token)
            if len(run) == 3:
                break
        elif run:
            break
    if not run:
        return None
    return " ".join(w.capitalize() if w.isascii() else w for w in run)[:60]


# ---------------------------------------------------------------- main parser

def parse_utterance(text: str, customers: list[dict], items: list[dict], confidence: float = 1.0) -> ParseResult:
    """Deterministically extract intent, lines, and customer candidates. No I/O."""
    confidence = max(0.0, min(1.0, float(confidence)))
    normalized = _normalize_text(text or "")

    house_hits: set[int] = set()
    for customer in customers:
        pattern = _house_pattern(customer.get("house"))
        if pattern and pattern.search(normalized):
            house_hits.add(customer["id"])
            normalized = pattern.sub(" __house__ ", normalized)
    normalized = _GENERIC_HOUSE.sub(" __house__ ", normalized)
    tokens = _tokenize(normalized)
    if not tokens:
        return ParseResult("unknown", confidence)

    command = voice_commands.detect_command(tokens)
    if command:
        return ParseResult(command[0], confidence, command=command[1])

    tag_hits: set[int] = set()
    for customer in customers:
        tag = (customer.get("tag") or "").strip().lower()
        if not tag:
            continue
        for k, token in enumerate(tokens):
            if (token == tag and k + 1 < len(tokens) and tokens[k + 1] in _TAG_SUFFIX) or token in {
                tag + s for s in _TAG_SUFFIX
            }:
                tag_hits.add(customer["id"])
                tokens[k] = "__tag__"

    items_by_id = {item["id"]: item for item in items}
    alias_map: dict[str, int] = {}
    for item in items:
        for alias in [item["name"].lower(), *(item.get("aliases") or "").split(",")]:
            alias = alias.strip().lower()
            if alias and " " not in alias:
                alias_map.setdefault(alias, item["id"])

    present = set(tokens)
    give_is_payment = bool(present & {"ne", "se"}) or "ko" not in present

    def cue(seg_tokens: list[str]) -> str | None:
        s = set(seg_tokens)
        if s & _PAYMENT_CUES:
            return "payment_received"
        if s & _SALE_CUES:
            return "credit_sale"
        if s & _GIVE:
            return "payment_received" if give_is_payment else "credit_sale"
        return None

    segments = _split_segments(tokens)
    seg_cues = [cue(seg) for seg, _ in segments]
    has_pay = "payment_received" in seg_cues
    has_sale = "credit_sale" in seg_cues
    default_money = "payment_received" if has_pay and not has_sale else "credit_sale"

    lines: list[_Line] = []
    any_numeric = False
    for (seg, is_correction), seg_cue in zip(segments, seg_cues):
        atoms = _atoms(seg, alias_map)
        any_numeric = any_numeric or any(a.kind in _NUMERIC for a in atoms)
        seg_payment = seg_cue == "payment_received"
        seg_lines, loose = _segment_lines(atoms, seg_payment)
        qtys = [a.value for a in loose if a.kind == "qty"]
        money = [a.value for a in loose if a.kind in ("amt", "bare")]

        if is_correction and lines:
            prev = lines[-1]
            if seg_lines:
                first = seg_lines[0]
                if prev.item_id is not None and first.quantity is None and first.bare is None and first.amount is None:
                    first.quantity, first.bare = prev.quantity, prev.bare
                lines[-1:] = seg_lines
            elif prev.item_id is not None:
                bares = [a.value for a in loose if a.kind == "bare"]
                amts = [a.value for a in loose if a.kind == "amt"]
                if qtys or bares:
                    prev.quantity, prev.bare = (qtys or bares)[0], None
                if amts:
                    prev.amount = amts[0]
            elif money:
                prev.amount, prev.bare = money[0], None
                if seg_cue:
                    prev.entry_type = seg_cue
            continue

        lines.extend(seg_lines)
        if not seg_lines and qtys and not money and lines and lines[-1].item_id is not None:
            lines[-1].quantity, lines[-1].bare = qtys[0], None  # "5 kilo kar do"
        elif money:
            lines.append(_Line(seg_cue or default_money, amount=money[0]))

    final = _finalize(lines, items_by_id, default_money)
    intent = _classify(tokens, final, any_numeric)
    customer_ids = _match_customers(tokens, house_hits, tag_hits, customers)
    if not customer_ids and not present & (_UDHAAR | (_PAYMENT_CUES - {"mila"}) | _GIVE):
        mentioned = dict.fromkeys(items_by_id[alias_map[t]]["name"] for t in tokens if t in alias_map)
        offer = voice_commands.detect_offer(tokens, normalized, list(mentioned))
        if offer:
            return ParseResult("broadcast_offer", confidence, command=offer)
        stock_result = _parse_stock(tokens, final, any_numeric, alias_map, confidence)
        if stock_result:
            return stock_result
    if final and _is_cash_sale(present, bool(customer_ids)):
        return ParseResult("cash_sale", confidence, _as_cash_lines(final))
    new_name = None if customer_ids else _name_candidate(tokens, alias_map)
    focus = summary_focus(tokens) if intent == "summary_query" else None
    return ParseResult(intent, confidence, final, customer_ids, new_name, focus)


def _parse_stock(tokens: list[str], lines: list[dict], any_numeric: bool, alias_map: dict[str, int],
                 confidence: float) -> ParseResult | None:
    """Shelf commands. Returns None for speech that is not about stock."""
    present = set(tokens)
    if voice_commands.is_low_stock_question(tokens):
        return ParseResult("low_stock_query", confidence)
    if "stock" not in present or present & (_CURRENCY | _CASH | _SOLD):
        return None
    mentioned = list(dict.fromkeys(alias_map[t] for t in tokens if t in alias_map))
    if mentioned and voice_commands.is_stop_tracking(present):
        return ParseResult("stock_untrack", confidence, command={"items": [{"item_id": i} for i in mentioned]})
    adding = bool(present & voice_commands.STOCK_ADD_VERBS)
    setting = bool(present & voice_commands.STOCK_SET_VERBS)
    if not mentioned:  # "stock add karo 20 kilo": which item?
        return ParseResult("stock_unclear", confidence) if any_numeric and (adding or setting) else None
    if present & {"ko", "ne"} and not (adding or setting):
        return None
    if not (any_numeric or adding or setting):
        return None  # e.g. "cheeni ka stock check" stays a business question
    quantities = []
    for line in lines:
        if line["item_id"] is None:
            break
        # A bare number for an item without a saved rate was read as rupees; here it is a quantity.
        # 5 "rupees" is 500 paise and means 5 units = 5000 thousandths.
        milli = line["quantity_milli"] or (line["amount_paise"] or 0) * 10
        quantities.append({"item_id": line["item_id"], "quantity_milli": milli})
    complete = (len(quantities) == len(lines) and quantities
                and sorted(q["item_id"] for q in quantities) == sorted(mentioned)
                and all(0 < q["quantity_milli"] <= limits.MAX_STOCK_MILLI for q in quantities))
    if not complete or adding == setting:  # unclear amount, or neither / both "add" and "set"
        return ParseResult("stock_unclear", confidence)
    return ParseResult("stock_add" if adding else "stock_set", confidence, command={"items": quantities})


def _is_cash_sale(present: set[str], customer_matched: bool) -> bool:
    """Cash purchase with no khata involved. 'Ramesh ne 500 cash diye' stays a payment."""
    if not present & _CASH or present & (_UDHAAR | _QUESTION):
        return False
    paying = bool(present & (_PAYMENT_CUES | _GIVE))
    if present & _SOLD:
        return not (customer_matched and paying)
    return not (customer_matched or paying or present & _PARTY_PARTICLES)


def _as_cash_lines(lines: list[dict]) -> list[dict]:
    # "2 kilo cheeni cash, 90 rupaye mile": the money received is that sale, not a second one.
    if any(line["item_id"] is not None for line in lines):
        lines = [l for l in lines if not (l["item_id"] is None and l["entry_type"] == "payment_received")]
    return [{**line, "entry_type": "cash_sale"} for line in lines]


def summary_focus(tokens: list[str]) -> dict:
    """Which period and topics a business question asks about."""
    present = set(tokens)
    if present & _PERIOD_WEEK:
        period = "last_7_days"
    elif present & _PERIOD_MONTH:
        period = "last_30_days"
    else:
        period = "today"
    topics = [topic for topic, words in _TOPIC_WORDS.items() if present & words]
    if not topics or topics == ["outstanding"] and present & {"aaj", "today"}:
        topics = ["sales", "outstanding"]
    return {"period": period, "topics": topics}


def _finalize(lines: list[_Line], items_by_id: dict[int, dict], default_money: str) -> list[dict]:
    out: list[dict] = []
    for line in lines:
        if line.item_id is not None:
            item = items_by_id[line.item_id]
            quantity, amount = line.quantity, line.amount
            if quantity is None and line.bare is not None:
                if item.get("unit_price_paise"):
                    quantity = line.bare
                elif amount is None:
                    amount = line.bare
            quantity_milli = to_milli(quantity) if quantity is not None else None
            amount_paise = to_paise(amount) if amount is not None else None
            if quantity_milli is not None and not 0 < quantity_milli <= limits.MAX_QUANTITY_MILLI:
                continue
            if amount_paise is not None and not 0 < amount_paise <= limits.MAX_AMOUNT_PAISE:
                continue
            out.append({"entry_type": "credit_sale", "item_id": line.item_id,
                        "quantity_milli": quantity_milli, "amount_paise": amount_paise})
        else:
            amount = line.amount if line.amount is not None else line.bare
            if amount is None:
                continue
            amount_paise = to_paise(amount)
            if not 0 < amount_paise <= limits.MAX_AMOUNT_PAISE:
                continue
            out.append({"entry_type": line.entry_type or default_money, "item_id": None,
                        "quantity_milli": None, "amount_paise": amount_paise})
    return out


def _classify(tokens: list[str], lines: list[dict], any_numeric: bool) -> str:
    present = set(tokens)
    if present & _UNDO and not lines:
        return "undo"
    if not any_numeric and (present & _CANCEL or (present and present <= _CANCEL_ALONE)):
        return "cancel"
    if not any_numeric and present & _CONFIRM and present <= (_CONFIRM | _CONFIRM_FILLER):
        return "confirm"
    if present & _REMINDER:
        return "send_reminder"
    if lines:
        types = {line["entry_type"] for line in lines}
        if types == {"credit_sale"}:
            return "credit_sale"
        if types == {"payment_received"}:
            return "payment_received"
        return "mixed_entry"
    if present & _BALANCE and not present & _SUMMARY:
        return "balance_query"
    if present & (_SUMMARY | _BALANCE):
        return "summary_query"
    return "unknown"


# ---------------------------------------------------------------- business Q&A phrasing

_PERIOD_LABEL = {"today": "Aaj", "last_7_days": "Pichhle 7 din mein", "last_30_days": "Pichhle 30 din mein"}
_PERIOD_LABEL_EN = {"today": "Today", "last_7_days": "In the last 7 days", "last_30_days": "In the last 30 days"}
_NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
_SUMMARY_SYSTEM_PROMPT = (
    "You are the voice of a kirana shop's khata app. Turn the JSON metrics into a short spoken answer "
    "(at most 3 sentences) in simple romanized Hinglish for the shopkeeper, covering only the requested "
    "topics and ending with the given tip. STRICT RULES: copy every rupee amount and quantity exactly as "
    "written in the JSON (keep the ₹ sign and commas); never calculate, round, convert, total or estimate "
    "anything; never add a number, percentage, date, item, customer or suggestion that is not in the JSON; "
    "if a value is missing, leave that topic out. Always call profit 'Margin on Sales', never cash profit. "
    'Reply with JSON only: {"answer": "<spoken answer>"}'
)
# English Voice Language: the same rules, but the answer must be in English only.
_SUMMARY_SYSTEM_PROMPT_EN = (
    _SUMMARY_SYSTEM_PROMPT.replace("in simple romanized Hinglish", "in simple English")
    + " Respond strictly in English: no Hindi or Hinglish words."
)


def summary_facts(metrics: dict, focus: dict, english: bool = False) -> dict:
    """Pre-formatted, display-ready facts. The only data the LLM ever sees."""
    from app.money import UNIT_LABEL, format_qty, format_rupees

    topics = focus["topics"]
    facts: dict = {"period": (_PERIOD_LABEL_EN if english else _PERIOD_LABEL)[focus["period"]], "topics": topics}
    if "sales" in topics:
        facts["udhaar_likha"] = format_rupees(metrics["credit_sales_paise"])
        facts["jama_hua"] = format_rupees(metrics["payments_paise"])
        if metrics.get("cash_sales_paise"):
            facts["cash_bikri"] = format_rupees(metrics["cash_sales_paise"])
            facts["kul_bikri"] = format_rupees(metrics["cash_sales_paise"] + metrics["credit_sales_paise"])
    if "margin" in topics:
        facts["margin_on_sales"] = format_rupees(metrics["margin_paise"])
        facts["costed_sales"] = format_rupees(metrics["costed_sales_paise"])
    if "top_item" in topics and metrics["top_items"]:
        top = metrics["top_items"][0]
        facts["top_item_so_far"] = {
            "name": top["name"],
            "quantity": f"{format_qty(top['quantity_milli'])} {UNIT_LABEL[top['unit']]}",
            "sales": format_rupees(top["sales_paise"]),
        }
    if "outstanding" in topics:
        facts["kul_baaki"] = format_rupees(metrics["total_outstanding_paise"])
        facts["customers_with_dues"] = metrics["customers_with_dues"]
    facts["tip"] = _tip(metrics, topics, english)
    return facts


def _tip(metrics: dict, topics: list[str], english: bool = False) -> str | None:
    """One tip grounded in item_stats (restock) or aged balances (overdue)."""
    from app.money import UNIT_LABEL, format_qty, format_rupees

    restock = None
    if metrics["top_items"]:
        top = max(metrics["top_items"], key=lambda i: i["quantity_milli"])
        qty = f"{format_qty(top['quantity_milli'])} {UNIT_LABEL[top['unit']]}"
        restock = (f"{top['name']} is selling the most ({qty} so far) — please check its stock." if english
                   else f"{top['name']} sabse zyada bik raha hai ({qty} ab tak) — iska stock check kar lijiye.")
    overdue = None
    if metrics["top_overdue"]:
        c = metrics["top_overdue"]
        old_30 = c["overdue_30_plus_paise"] > 0
        amount = format_rupees(c["overdue_30_plus_paise"] if old_30 else c["overdue_paise"])
        if english:
            age = "more than 30 days" if old_30 else "more than a week"
            overdue = f"{c['name']}'s {amount} is {age} old — send a reminder."
        else:
            age = "30 din" if old_30 else "ek hafte"
            overdue = f"{c['name']} ka {amount} {age} se purana hai — reminder bhejiye."
    if "restock" in topics or "top_item" not in topics and not overdue:
        return restock or overdue
    return overdue or restock


def template_summary(facts: dict) -> str:
    """Deterministic Hinglish answer built only from `facts`."""
    parts = []
    period = facts["period"]
    if "udhaar_likha" in facts:
        parts.append(f"{period} {facts['udhaar_likha']} ka udhaar likha gaya aur {facts['jama_hua']} jama hue.")
    if "cash_bikri" in facts:
        parts.append(f"Cash bikri {facts['cash_bikri']}, kul bikri {facts['kul_bikri']}.")
    if "margin_on_sales" in facts:
        if facts["costed_sales"] == "₹0":
            parts.append(f"{period} cost price wale items ki bikri nahi hui, isliye Margin on Sales nahi bana.")
        else:
            parts.append(f"{period} Margin on Sales {facts['margin_on_sales']} rahi, {facts['costed_sales']} ki bikri par.")
    if "top_item_so_far" in facts:
        top = facts["top_item_so_far"]
        parts.append(f"Ab tak sabse zyada {top['name']} bika — {top['quantity']}, {top['sales']}.")
    elif "top_item" in facts["topics"]:
        parts.append("Abhi item-wise bikri ka data nahi hai.")
    if "kul_baaki" in facts:
        parts.append(f"Kul baaki {facts['kul_baaki']} hai, {facts['customers_with_dues']} customers par.")
    if facts.get("tip"):
        parts.append(f"Salah: {facts['tip']}")
    return " ".join(parts)


def template_summary_en(facts: dict) -> str:
    """Deterministic English answer built only from `facts` (English Voice Language)."""
    parts = []
    period = facts["period"]
    if "udhaar_likha" in facts:
        parts.append(f"{period}, {facts['udhaar_likha']} was given on credit and {facts['jama_hua']} was received.")
    if "cash_bikri" in facts:
        parts.append(f"Cash sales are {facts['cash_bikri']}, and total sales are {facts['kul_bikri']}.")
    if "margin_on_sales" in facts:
        if facts["costed_sales"] == "₹0":
            parts.append(f"{period}, no items with a cost price were sold, so there is no Margin on Sales.")
        else:
            parts.append(f"{period}, Margin on Sales is {facts['margin_on_sales']} on {facts['costed_sales']} of sales.")
    if "top_item_so_far" in facts:
        top = facts["top_item_so_far"]
        parts.append(f"The top seller so far is {top['name']} — {top['quantity']}, {top['sales']}.")
    elif "top_item" in facts["topics"]:
        parts.append("There is no item-wise sales data yet.")
    if "kul_baaki" in facts:
        parts.append(f"Total outstanding is {facts['kul_baaki']}, across {facts['customers_with_dues']} customers.")
    if facts.get("tip"):
        parts.append(f"Tip: {facts['tip']}")
    return " ".join(parts)


def _allowed_numbers(value) -> set[str]:
    if isinstance(value, dict):
        return set().union(*(_allowed_numbers(v) for v in value.values())) if value else set()
    if isinstance(value, list):
        return set().union(*(_allowed_numbers(v) for v in value)) if value else set()
    return {m.replace(",", "") for m in _NUMBER_RE.findall(str(value))}


def is_grounded(answer: str, facts: dict) -> bool:
    """True when every number in `answer` appears verbatim in `facts`."""
    spoken = {m.replace(",", "") for m in _NUMBER_RE.findall(answer.translate(_NATIVE_DIGITS))}
    return spoken <= _allowed_numbers(facts)


def phrase_summary(metrics: dict, focus: dict, language: str = "hi-IN") -> tuple[str, str]:
    """Return (answer, source). Live LLM phrasing only if grounded; otherwise the template.

    `language` "en-IN" gives an English answer (template and LLM); anything else stays Hinglish.
    """
    english = language == "en-IN"
    facts = summary_facts(metrics, focus, english)
    fallback = template_summary_en(facts) if english else template_summary(facts)
    if not llm_available() or not api_usage.reserve():
        return fallback, "template"
    metrics_module.incr("upstream_llm_calls")
    answer = _with_deadline(_chat_json, _SUMMARY_SYSTEM_PROMPT_EN if english else _SUMMARY_SYSTEM_PROMPT,
                            json.dumps(facts, ensure_ascii=False), "answer", 1024)
    if not answer:
        return fallback, "template"
    if len(answer) > 400 or not is_grounded(answer, facts):
        metrics_module.incr("llm_summary_rejected")
        log.warning("LLM summary rejected: ungrounded or too long; using template")
        return fallback, "template"
    return answer, "llm"


# ---------------------------------------------------------------- audio helpers

def audio_duration_seconds(audio: bytes, declared_ms: int | None) -> float | None:
    """Exact duration for WAV; otherwise trust the client's declared duration."""
    if len(audio) >= 12 and audio[:4] == b"RIFF" and audio[8:12] == b"WAVE":
        offset, byte_rate, data_size = 12, None, None
        while offset + 8 <= len(audio):
            chunk_id, size = audio[offset:offset + 4], struct.unpack("<I", audio[offset + 4:offset + 8])[0]
            if chunk_id == b"fmt " and offset + 16 <= len(audio):
                byte_rate = struct.unpack("<I", audio[offset + 16:offset + 20])[0]
            elif chunk_id == b"data":
                data_size = min(size, len(audio) - offset - 8)
                break
            offset += 8 + size + (size % 2)
        if byte_rate and data_size is not None:
            return data_size / byte_rate
    return declared_ms / 1000 if declared_ms is not None else None


# ---------------------------------------------------------------- upstream hooks
# Request shapes follow docs.sarvam.ai (read 2026-11-27):
#   STT  POST /speech-to-text        multipart: file, model, language_code  -> {"transcript": ...}
#   TTS  POST /text-to-speech        JSON: text, language_code, model       -> {"audios": [base64 wav]}
#   Chat POST /v2/chat/completions   JSON: model, messages, response_format -> choices[0].message.content
#        (rechecked 2026-11-29: /v1 and /v2 both serve sarvam-105b; only the /v1 page documents
#        reasoning_effort=null for it, so max_tokens leaves room in case reasoning stays on)
# All use the `api-subscription-key` header. Keys and transcripts are never logged.

_SARVAM_BASE = "https://api.sarvam.ai"
_OPENAI_CHAT = "https://api.openai.com/v1/chat/completions"
# A timed-out call keeps its worker thread until httpx gives up, so speech gets its own pool:
# slow STT / LLM calls must never leave a reply's audio queued behind them, and vice versa.
_EXECUTOR = ThreadPoolExecutor(max_workers=8, thread_name_prefix="bolpe-upstream")
_TTS_EXECUTOR = ThreadPoolExecutor(max_workers=4, thread_name_prefix="bolpe-tts")
_HTTP: httpx.Client | None = None
ROUTER_INTENTS = (
    "navigate", "change_ui_language", "change_voice", "record_udhaar", "record_cash", "record_payment",
    "stock_update", "stock_query", "send_reminder", "broadcast_offer", "business_qa", "add_customer",
)
_ROUTER_SYSTEM_PROMPT = (
    "You route a kirana shopkeeper's spoken command (Hindi, Hinglish, Tamil or English) for a khata app. "
    "Reply with one JSON object only. Keys: "
    f'"intent": one of {", ".join(ROUTER_INTENTS)}, unknown. '
    '"command": the same request as ONE short romanized Hinglish command, e.g. '
    "'Ramesh Gupta ko 2 kilo cheeni udhaar' or 'Ramesh Gupta 300 rupaye jama' or 'cash sale 150'. "
    'Add only when relevant: "tab": home, customers, analytics or settings (navigate); '
    '"ui_language": hinglish, en, hi or ta (change_ui_language: the text on screen); '
    '"voice_gender": female or male, and "preferred_language": auto, en-IN, hi-IN or ta-IN (change_voice: '
    'the spoken voice); "customer_name" (add_customer). '
    "Words such as Home, Customers, Analytics, Settings, Screen or App are never a customer name. "
    "record_udhaar is credit given, record_payment is money received, record_cash is a sale paid in cash "
    "with no account. Keep every name, item, quantity and amount exactly as spoken. Never add or guess "
    "numbers, items or names. If unsure, use unknown."
)
# The route is a small JSON object (~60 tokens) and reasoning is switched off, so keep replies short
# and fast. If the endpoint ever reasons anyway, the reply comes back empty and the parser's reading is used.
_ROUTER_MAX_TOKENS = 180


def live_voice_enabled() -> bool:
    """Is live Sarvam voice configured?"""
    return not config.MOCK_MODE and bool(config.SARVAM_API_KEY)


def live_voice_active() -> bool:
    """Configured and still within today's call allowance."""
    return live_voice_enabled() and not api_usage.limit_reached()


def llm_available() -> bool:
    if config.MOCK_MODE:
        return False
    if config.LLM_PROVIDER.lower() == "openai":
        return bool(config.OPENAI_API_KEY)
    return bool(config.SARVAM_API_KEY)


def _error_code(response: httpx.Response) -> str:
    """The provider's short error code (e.g. "invalid_request_error"), never its message,
    which can quote the request text."""
    try:
        error = response.json().get("error")
        code = error.get("code") or error.get("type") if isinstance(error, dict) else None
    except (ValueError, AttributeError):
        return "-"
    return code if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,60}", code) else "-"


def _raise_for_provider_error(response: httpx.Response) -> None:
    response.raise_for_status()
    try:
        body = response.json()
    except ValueError:
        return
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        raise httpx.HTTPStatusError(
            "upstream returned an error payload", request=response.request, response=response)


def _with_deadline(fn, *args, timeout: float | None = None, executor: ThreadPoolExecutor | None = None):
    """Run an upstream call with a hard wall-clock cap; None on timeout or error.

    Failures are logged with the HTTP status, reason and error code only: no keys or user text."""
    limit = timeout or limits.UPSTREAM_TIMEOUT_SECONDS
    future = (executor or _EXECUTOR).submit(fn, *args)
    name = getattr(fn, "__name__", "call")
    try:
        return future.result(timeout=limit)
    except FutureTimeout:
        metrics_module.incr("upstream_timeouts")
        log.warning("upstream call timed out (%s) after %.1f s", name, limit)
    except httpx.HTTPStatusError as error:
        metrics_module.incr("upstream_errors")
        response = error.response
        log.warning("upstream call failed (%s): HTTP %s %s, code %s", name, response.status_code,
                    response.reason_phrase, _error_code(response))
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
        metrics_module.incr("upstream_errors")
        log.warning("upstream call failed (%s): %s", name, type(error).__name__)
    return None


def _client(timeout: float | None = None) -> httpx.Client:
    """One shared client, so calls reuse an open HTTPS connection instead of a new TLS handshake
    each time. httpx clients are thread-safe; each request passes its own timeout."""
    global _HTTP
    if _HTTP is None:
        # Kept open 5 minutes: commands in a shop are often minutes apart, and a fresh TLS
        # handshake to Sarvam adds about a second to the first call.
        _HTTP = httpx.Client(timeout=limits.UPSTREAM_TIMEOUT_SECONDS,
                             limits=httpx.Limits(max_keepalive_connections=8, keepalive_expiry=300))
    return _HTTP


_last_warm = 0.0


def warm_up() -> None:
    """Open the HTTPS connection to Sarvam in the background (called when the mic is tapped), so
    the recording's speech-to-text call does not pay for the handshake. Sends no key and no data,
    is not billed, and runs at most once every 20 seconds. Errors are ignored."""
    global _last_warm
    if not live_voice_enabled() or time.monotonic() - _last_warm < 20:
        return
    _last_warm = time.monotonic()

    def touch() -> None:
        try:
            _client().head(_SARVAM_BASE, timeout=3)
        except Exception:  # noqa: BLE001 - only a warm-up; the real call reports real errors
            pass

    _EXECUTOR.submit(touch)


def _sarvam_stt(audio: bytes, filename: str, content_type: str, language: str) -> tuple[str, float, str | None]:
    """(transcript, confidence, detected language); ("", 0.0, None) when Sarvam heard nothing;
    raises on an HTTP error (no credits, bad key, ...).

    `language` is hi-IN / en-IN / ta-IN, or "unknown" (documented: Sarvam auto-detects and
    returns the detected `language_code`) when the shop's Voice Language is Auto. The MIME type
    is sent bare ("audio/webm", never "audio/webm;codecs=opus")."""
    response = _client().post(
        f"{_SARVAM_BASE}/speech-to-text",
        headers={"api-subscription-key": config.SARVAM_API_KEY},
        data={"model": config.SARVAM_STT_MODEL, "language_code": language},
        files={"file": (filename, audio, content_type.split(";")[0].strip())},
        timeout=limits.UPSTREAM_TIMEOUT_SECONDS,
    )
    _raise_for_provider_error(response)
    body = response.json()
    transcript = body.get("transcript")
    if not isinstance(transcript, str) or not transcript.strip():
        request_id = body.get("request_id")
        log.warning("speech-to-text returned an empty transcript (request_id %s, %d audio bytes)",
                    request_id if isinstance(request_id, str) and len(request_id) <= 80 else "-", len(audio))
        return "", 0.0, None
    detected = body.get("language_code")
    detected = detected if detected in voice_commands.LANGUAGES else None
    return transcript.strip()[:500], 0.9, detected  # Sarvam STT returns no per-utterance confidence


def _chat_object(system_prompt: str, user_content: str, max_tokens: int) -> dict | None:
    """One chat completion in JSON mode; returns the parsed object, or None."""
    payload = {
        "model": config.LLM_MODEL,
        "temperature": 0,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_content}],
    }
    if config.LLM_PROVIDER.lower() == "openai":
        url, headers = _OPENAI_CHAT, {"Authorization": f"Bearer {config.OPENAI_API_KEY}"}
    else:
        url, headers = f"{_SARVAM_BASE}/v2/chat/completions", {"api-subscription-key": config.SARVAM_API_KEY}
        # sarvam-105b reasons by default and reasoning tokens count against max_tokens;
        # a phrasing task needs none, and leaving it on can return empty content.
        payload["reasoning_effort"] = None
    response = _client().post(url, headers=headers, json=payload, timeout=limits.UPSTREAM_TIMEOUT_SECONDS)
    _raise_for_provider_error(response)
    content = response.json()["choices"][0]["message"].get("content")
    if not isinstance(content, str) or not content.strip():
        log.warning("chat completion returned empty assistant content")
        return None
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()
    content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content)
    value = json.loads(content) if content else None
    if not isinstance(value, dict):
        log.warning("chat completion returned a non-object JSON value")
        return None
    return value


def _chat_json(system_prompt: str, user_content: str, key: str, max_tokens: int) -> str | None:
    """Like `_chat_object`, returning only the string at `key`."""
    value = (_chat_object(system_prompt, user_content, max_tokens) or {}).get(key)
    if not isinstance(value, str) or not value.strip():
        log.warning("chat completion omitted its expected response field")
        return None
    return value.strip()


def _sarvam_tts(text: str, language: str, speaker: str) -> str | None:
    # Body checked against docs.sarvam.ai 2026-11-29: `text` + `language_code` (not the older
    # `inputs` / `target_language_code`); "priya" and "shubh" are bulbul:v3 speakers.
    response = _client().post(
        f"{_SARVAM_BASE}/text-to-speech",
        headers={"api-subscription-key": config.SARVAM_API_KEY},
        # MP3 is ~4x smaller than the default WAV for the same speech, so phones get it sooner.
        json={"text": text[:2500], "language_code": language, "model": config.SARVAM_TTS_MODEL,
              "speaker": speaker, "output_audio_codec": "mp3", "pace": limits.TTS_PACE},
        timeout=limits.TTS_TIMEOUT_SECONDS,
    )
    _raise_for_provider_error(response)
    audios = response.json().get("audios")
    if not isinstance(audios, list) or not audios or not isinstance(audios[0], str):
        log.warning("text-to-speech returned no audio content")
        return None
    return audios[0]


def transcribe(audio: bytes, filename: str, content_type: str,
               language: str) -> tuple[str, float, str | None] | None:
    """(transcript, confidence, detected language or None); ("", 0.0, None) when nothing was
    heard; None when live voice is off, the daily cap is reached, or Sarvam failed or timed out."""
    if not live_voice_enabled() or not api_usage.reserve():
        return None
    metrics_module.incr("upstream_stt_calls")
    return _with_deadline(_sarvam_stt, audio, filename or "voice.webm", content_type or "audio/webm", language)


def llm_route(text: str) -> dict | None:
    """The live LLM's reading of one utterance. Untrusted: `intent_router` validates it."""
    if not llm_available() or not api_usage.reserve():
        return None
    metrics_module.incr("upstream_llm_calls")
    return _with_deadline(_chat_object, _ROUTER_SYSTEM_PROMPT, text, _ROUTER_MAX_TOKENS)


def synthesize(text: str, language: str, voice_gender: str = "female") -> str | None:
    if not live_voice_enabled() or not api_usage.reserve():
        return None
    metrics_module.incr("upstream_tts_calls")
    return _with_deadline(_sarvam_tts, text, language, TTS_SPEAKERS[voice_gender],
                          timeout=limits.TTS_TIMEOUT_SECONDS, executor=_TTS_EXECUTOR)
