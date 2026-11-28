"""Pure, deterministic helpers for voice control: language detection, app commands,
hands-free yes/no replies, and spoken phrasing. No I/O.

Command matching is deliberately strict: an utterance is a command only if *every* word
belongs to that command's vocabulary, so ledger speech is never mistaken for one.
"""

from __future__ import annotations

import re

LANGUAGES = ("en-IN", "hi-IN", "ta-IN")

# ---------------------------------------------------------------- language detection

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_TAMIL = re.compile(r"[஀-௿]")
# Words that mark romanized text as Hindi / Hinglish (not ordinary English words).
_HINGLISH = frozenset("""
ko ke ka ki ne se hai hain aur nahi nahin rupaye rupay likh likho diye diya jama udhaar udhar
baaki baki kitna kitne kitni aaj dikhao kholo lagao chuno karo kar mein biki bika becha beche
bhejo wale wala kaunsa kya pichle pichhle hafte hisaab hisab bikri aadha dedh dhai paav paanch
haan yaad mahine sabse bolo boliye badlo zyada koi kaat cheeni atta doodh nakad mila mile
""".split())


def detect_language(text: str) -> str:
    """'ta-IN' for Tamil script, 'hi-IN' for Hindi/Hinglish, otherwise 'en-IN'."""
    if _TAMIL.search(text or ""):
        return "ta-IN"
    if _DEVANAGARI.search(text or ""):
        return "hi-IN"
    words = set(re.findall(r"[a-z]+", (text or "").lower()))
    return "hi-IN" if words & _HINGLISH else "en-IN"


# ---------------------------------------------------------------- app commands
# All functions below take romanized tokens from voice_pipeline's tokenizer.

_TABS = {
    "home": "home", "customers": "customers", "customer": "customers", "grahak": "customers",
    "analytics": "analytics", "settings": "settings", "setting": "settings",
}
_NAV_VERBS = {"dikhao", "dikha", "dikhaiye", "kholo", "khol", "kholiye", "open", "show", "go", "jao",
              "chalo", "switch"}
_NAV_FILLERS = {"to", "the", "tab", "page", "screen", "pe", "par", "mein", "me", "ko", "please", "do",
                "wapas", "back", "kar", "karo"}
_GENDERS = {"female": "female", "ladies": "female", "mahila": "female", "aurat": "female",
            "male": "male", "gents": "male", "mard": "male", "purush": "male"}
_LANGUAGE_WORDS = {"english": "en-IN", "angrezi": "en-IN", "hindi": "hi-IN", "tamil": "ta-IN",
                   "auto": "auto", "automatic": "auto"}
_VOICE_TRIGGERS = {"voice", "awaaz", "awaz", "speak", "talk", "switch", "language", "bhasha", "bolo",
                   "boliye", "lagao", "chuno", "chunein", "karo", "kardo", "change", "badlo", "select",
                   "use", "set", "mein", "me", "in"}
_VOICE_FILLERS = {"to", "the", "a", "please", "do", "kar", "ki", "ka", "wali", "wala", "now", "ab", "main"}
_CSV_ANCHORS = {"csv", "export"}
_CSV_WORDS = _CSV_ANCHORS | {"download", "karo", "kar", "do", "nikalo", "nikal", "backup", "ledger",
                             "khata", "data", "file", "please", "my", "the", "ka", "ki", "de", "dijiye"}
_PIN_CHANGE = {"change", "badlo", "badal", "badlna", "badaldo", "set", "naya", "new", "reset", "update",
               "rakho", "rakhna"}

COMMAND_VOCAB = (set(_TABS) | _NAV_VERBS | set(_GENDERS) | set(_LANGUAGE_WORDS) | _VOICE_TRIGGERS
                 | _CSV_WORDS | _PIN_CHANGE | {"pin"})


def detect_command(tokens: list[str]) -> tuple[str, dict] | None:
    """Return (intent, payload) for app-control speech, else None."""
    words = [t for t in tokens if t != ","]
    present = set(words)
    if not present:
        return None

    # The Shop PIN can never be changed by voice. Checked first so digits are never read as money.
    if "pin" in present and (present & _PIN_CHANGE or any(re.fullmatch(r"\d{4}", t) for t in words)):
        return "pin_change_blocked", {}

    tabs = {_TABS[t] for t in present if t in _TABS}
    if len(tabs) == 1 and present & _NAV_VERBS and present <= set(_TABS) | _NAV_VERBS | _NAV_FILLERS:
        return "navigate", {"tab": tabs.pop()}

    genders = {_GENDERS[t] for t in present if t in _GENDERS}
    languages = {_LANGUAGE_WORDS[t] for t in present if t in _LANGUAGE_WORDS}
    allowed = set(_GENDERS) | set(_LANGUAGE_WORDS) | _VOICE_TRIGGERS | _VOICE_FILLERS
    if ((genders or languages) and len(genders) <= 1 and len(languages) <= 1
            and present & _VOICE_TRIGGERS and present <= allowed):
        changes = {}
        if genders:
            changes["voice_gender"] = genders.pop()
        if languages:
            changes["preferred_language"] = languages.pop()
        return "set_voice", changes

    if present & _CSV_ANCHORS and present <= _CSV_WORDS:
        return "export_csv", {}
    return None


# ---------------------------------------------------------------- hands-free yes / no

_STRONG_YES = {"haan", "ha", "han", "haa", "haanji", "yes", "yeah", "confirm", "aamaa", "aama"}
_YES = _STRONG_YES | {"likh", "likho", "likhdo", "save", "ok", "okay", "sahi", "theek", "thik", "seri",
                      "pakka", "done"}
_NO = {"nahi", "nahin", "nai", "no", "not", "dont", "don", "cancel", "mat", "rehne", "vendam", "ruko",
       "stop", "illa", "chhodo", "chodo"}
_REPLY_FILLERS = {"ji", "hai", "kar", "karo", "kardo", "do", "de", "dijiye", "please", "bilkul", "it",
                  "t", "do", "yeh", "ye", "isko"}


def classify_reply(tokens: list[str]) -> str:
    """'confirm' | 'cancel' | 'unclear' for a spoken answer to "Confirm karein?".

    Money is saved on 'confirm', so anything with an unknown word, a number, or mixed
    yes/no signals is 'unclear' and leaves the pop-up waiting.
    """
    present = {t for t in tokens if t != ","}
    if not present or not present <= (_YES | _NO | _REPLY_FILLERS):
        return "unclear"
    if present & _NO:
        return "unclear" if present & _STRONG_YES else "cancel"
    return "confirm" if present & _YES else "unclear"


# ---------------------------------------------------------------- spoken phrasing

_TAB_NAMES = {"home": "Home", "customers": "Customers", "analytics": "Analytics", "settings": "Settings"}


def _money(paise: int) -> str:
    rupees, rem = divmod(abs(paise), 100)
    return f"{rupees:,}.{rem:02d} rupees" if rem else f"{rupees:,} rupees"


def _hinglish_speech(text: str) -> str:
    """Make the on-screen Hinglish prompt read naturally aloud."""
    return re.sub(r"₹\s?([\d,]+(?:\.\d+)?)", r"\1 rupaye", text).replace("—", ",")


def _english_lines(lines: list[dict]) -> str:
    parts = []
    for line in lines:
        amount = _money(line["amount_paise"])
        if line["entry_type"] == "payment_received":
            parts.append(f"{amount} received")
        else:
            what = f"{line['description']}, {amount}" if line["item_id"] is not None else amount
            parts.append(f"{what} on credit" if line["entry_type"] == "credit_sale" else what)
    return ", ".join(parts)


def _english_speech(result: dict) -> str | None:
    status, intent = result["status"], result["intent"]
    if status == "ready":
        if intent == "cash_sale":
            return f"Cash sale, no udhaar. {_english_lines(result['lines'])}. Please confirm."
        name = result["customer"]["name"] if result["customer"] else result["new_customer_name"]
        advance = (f" This creates an advance balance of {_money(result['advance_paise'])}."
                   if result["advance_paise"] else "")
        return f"{name}: {_english_lines(result['lines'])}.{advance} Please confirm."
    if status == "disambiguate":
        return "Which one: " + " or ".join(o["label"] for o in result["options"]) + "?"
    if status == "new_customer":
        return f"{result['new_customer_name']} is not in your list. Add as a new customer?"
    if status == "needs_amount":
        item = result["lines"][result["missing_amount_lines"][0]]["item_name"]
        return f"There is no saved rate for {item}. How many rupees?"
    if status == "retry":
        if result["prompt"].startswith("Kis customer"):
            return "Whose account is this? Please say it again with the name."
        return "I could not hear that clearly. Please say it again."
    if status == "unknown":
        return "Sorry, I did not understand. Try saying: Ramesh ko 2 kilo cheeni."
    if intent == "balance_query" and result["customer"]:
        name, balance = result["customer"]["name"], result["customer"]["balance_paise"]
        if balance > 0:
            return f"{name} has {_money(balance)} due."
        return f"{name} has {_money(-balance)} in advance." if balance < 0 else f"{name} has nothing due."
    if intent == "send_reminder" and result["reminder"]:
        if result["reminder"]["wa_link"]:
            return f"The reminder for {result['customer']['name']} is ready."
        return "A reminder cannot be sent for this customer."
    if intent == "navigate":
        return f"Opening {_TAB_NAMES[result['navigate_to']]}."
    if intent == "set_voice":
        return "Voice settings updated."
    if intent == "export_csv":
        return "Enter your PIN to download the CSV."
    if intent == "pin_change_blocked":
        return "The PIN cannot be changed by voice. Please change it in Settings."
    if intent == "undo":
        return "Undoing the last entry." if result["undo_group_id"] else "There is no recent entry to undo."
    if intent in ("confirm", "cancel"):
        return "Okay." if intent == "confirm" else "Cancelled."
    return None  # e.g. business Q&A: keep the grounded Hinglish answer


def speech_text(result: dict, reply_language: str) -> str:
    """What to read aloud. Tamil has no translated phrasing yet, so it uses English."""
    if reply_language != "hi-IN":
        english = _english_speech(result)
        if english:
            return english
    if result["intent"] == "send_reminder" and result.get("reminder") and result["reminder"]["wa_link"]:
        return f"{result['customer']['name']} ka reminder tayyar hai."
    return _hinglish_speech(result["prompt"])
