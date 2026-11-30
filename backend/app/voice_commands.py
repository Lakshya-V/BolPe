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
naya nayi jodo jodiye jao
""".split())


# English command words. Romanized speech with one of these and no Hindi grammar word is English,
# even if it names a Hindi item: "Add 2 kilo cheeni to Ramesh" gets an English reply.
_ENGLISH_COMMAND = frozenset({"add", "credit", "paid", "payment", "show", "open", "settings", "analytics",
                              "what", "balance"})
# Hinglish words that are grammar, not item names or numbers ("cheeni", "paanch" are fine in English).
_HINDI_GRAMMAR = _HINGLISH - frozenset("""
rupaye rupay cheeni atta doodh nakad aadha dedh dhai paav paanch
""".split())


def detect_language(text: str, stt_language: str | None = None) -> str:
    """'ta-IN' for Tamil script, 'hi-IN' for Hindi/Hinglish, otherwise 'en-IN'.

    Romanized speech is English when speech-to-text detected English (`stt_language`
    "en-IN") or it has an English command word, as long as no Hindi grammar word
    ("ko", "ka", "hai", "kitna", "udhaar", "jama", "likho", "dikhao", ...) was said."""
    if _TAMIL.search(text or ""):
        return "ta-IN"
    if _DEVANAGARI.search(text or ""):
        return "hi-IN"
    lowered = (text or "").lower()
    words = set(re.findall(r"[a-z]+", lowered))
    if not words & _HINDI_GRAMMAR and (
            stt_language == "en-IN" or words & _ENGLISH_COMMAND or re.search(r"\bhow much\b", lowered)):
        return "en-IN"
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
                "wapas", "back", "kar", "karo", "zara", "mujhe", "bhai", "ab", "na"}
# Display Language (screen text). It needs a "screen" word, so "Switch to Hindi" stays a voice command.
_UI_ANCHORS = {"screen", "display", "app", "ui"}
_UI_LANGUAGES = {"hinglish": "hinglish", "english": "en", "angrezi": "en", "hindi": "hi", "tamil": "ta"}
_UI_FILLERS = {"language", "bhasha", "text", "mein", "me", "in", "to", "the", "a", "please", "karo", "kardo",
               "kar", "do", "dikhao", "dikha", "dikhaiye", "show", "badlo", "badal", "change", "switch", "set",
               "rakho", "ko", "ki", "ka", "chuno", "lagao", "select", "use", "ab", "zara"}
UI_REPLIES = {  # Display Language -> (reply language, spoken confirmation)
    "hinglish": ("hi-IN", "Screen ab Hinglish mein hai"),
    "en": ("en-IN", "The screen is now in English"),
    "hi": ("hi-IN", "स्क्रीन अब हिन्दी में है"),
    "ta": ("ta-IN", "திரை இப்போது தமிழில் உள்ளது"),
}
_CUSTOMER_WORDS = {"customer", "customers", "grahak"}
_ADD_CUSTOMER_VERBS = {"add", "jodo", "jod", "jodna", "create", "banao", "naya", "nayi", "new"}
_ADD_CUSTOMER_FILLERS = {"ek", "a", "karo", "kar", "do", "kardo", "please", "ko", "hai", "karna"}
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

# ---------------------------------------------------------------- stock

_LOW_WORDS = {"hone", "ho", "wala", "wale", "waala", "raha", "rahe", "rahi", "gaya", "gaye", "kya",
              "kaunsa", "kaun", "kaunsi"}
STOCK_ADD_VERBS = {"add", "jodo", "jod", "daalo", "dalo", "badhao", "aaya", "aayi", "aaye", "plus"}
STOCK_SET_VERBS = {"set", "rakho", "rakh", "update"}
_STOCK_STOP = {"band", "stop", "off", "disable"}


def is_low_stock_question(tokens: list[str]) -> bool:
    """'Kya khatam hone wala hai?', 'Low stock items dikhao'. Never matches speech with digits."""
    present = set(tokens)
    if any(t[:1].isdigit() for t in tokens):
        return False
    return bool(("stock" in present and present & {"low", "kam"})
                or ("khatam" in present and present & _LOW_WORDS)
                or {"running", "low"} <= present)


def is_stop_tracking(present: set[str]) -> bool:
    return bool("stock" in present and (present & _STOCK_STOP or ("tracking" in present and "hatao" in present)))


# ---------------------------------------------------------------- offer broadcast

_OFFER_WORDS = {"offer", "offers", "discount", "chhoot", "chhut"}
_BROADCAST_VERBS = {"bhejo", "bhej", "bhejdo", "bhejiye", "banao", "bana", "banaiye", "send",
                    "broadcast", "create", "make", "sabko", "sab", "sabhi", "everyone", "all"}
_FESTIVALS = {
    "diwali": "Diwali", "deepavali": "Diwali", "holi": "Holi", "eid": "Eid", "pongal": "Pongal",
    "navratri": "Navratri", "dussehra": "Dussehra", "christmas": "Christmas", "onam": "Onam",
    "rakhi": "Raksha Bandhan", "lohri": "Lohri",
}
_NEW_WORDS = {"naya", "nayi", "naye", "new"}
_ARRIVAL_WORDS = {"aaya", "aayi", "aaye", "arrived", "stock", "aa"}
_PERCENT = re.compile(r"(?<!\d)(\d{1,3})\s*(?:%|percent|per\s+cent|pratishat|fisadi|takka|प्रतिशत)")
_NEW_ITEM = re.compile(
    r"\b(?:naya|nayi|naye|new)\b\s+(.{1,60}?)\s+(?:aaya|aayi|aaye|aa\s+gaya|aa\s+gayi|aa\s+gaye|arrived|offer)\b")


# "5 rupaye off", "rs 5 discount", "5 rupees ki chhoot"
_RUPEES_OFF = re.compile(
    r"(?<![\d.])(\d{1,5}(?:\.\d{1,2})?)\s*(?:rupaye|rupay|rupees|rupee|rs|₹)\s*(?:ka\s+|ki\s+)?"
    r"(?:off|discount|chhoot|chhut|kam)\b|(?:₹|\brs)\s*(\d{1,5}(?:\.\d{1,2})?)\s*(?:off|discount|chhoot|chhut)\b")
# An item BolPe doesn't stock: "ghee par 10% off"
_BEFORE_PAR = re.compile(r"([^\s\d,]{2,30})\s+par\b")
_NOT_ITEMS = {"is", "iss", "whatsapp", "phone", "sab", "sabko", "dukaan", "shop", "rupaye", "rupees", "percent",
              "weekend", "stock", "saman", "samaan", "maal", "item", "sale", "bill"}


def detect_offer(tokens: list[str], normalized: str, shop_items: list[str]) -> dict | None:
    """Offer parameters for broadcast speech such as 'Diwali 10% discount offer sabko bhejo'."""
    present = set(tokens)
    if not (present & _OFFER_WORDS and present & _BROADCAST_VERBS):
        return None
    percent = _PERCENT.search(normalized)
    discount = int(percent.group(1)) if percent and 1 <= int(percent.group(1)) <= 90 else None
    occasion = next((_FESTIVALS[t] for t in tokens if t in _FESTIVALS), None)
    if "year" in present and present & _NEW_WORDS:
        occasion = occasion or "New Year"
    joined = " ".join(tokens)
    rupees = _RUPEES_OFF.search(joined)
    discount_text = None
    if discount:
        discount_text = f"{discount}%"
    elif rupees and not percent:
        discount_text = f"₹{rupees.group(1) or rupees.group(2)} off"

    item = " aur ".join(shop_items) or None
    if item is None:
        unknown = _BEFORE_PAR.search(joined)
        if unknown:
            word = unknown.group(1)
            if word not in _NOT_ITEMS | _OFFER_WORDS | _BROADCAST_VERBS | set(_FESTIVALS):
                item = word.capitalize() if word.isascii() else word

    if present & _NEW_WORDS and present & _ARRIVAL_WORDS:
        template = "new_stock"
        match = _NEW_ITEM.search(normalized)
        if match:  # keeps the spoken words, e.g. "Basmati Chawal"
            words = [w for w in match.group(1).split() if w not in {"stock", "saman", "samaan", "maal", "item", ","}]
            item = " ".join(w.capitalize() if w.isascii() else w for w in words) or item
    elif "weekend" in present:
        template = "weekend"
    elif item and not occasion:
        template = "item"  # an item discount, with no festival greeting
    else:
        template = "festival"
    return {"template": template, "occasion": occasion if template == "festival" else None,
            "discount_percent": discount, "discount_text": discount_text,
            "item_name": item[:40] if item else None}


COMMAND_VOCAB = (set(_TABS) | _NAV_VERBS | set(_GENDERS) | set(_LANGUAGE_WORDS) | _VOICE_TRIGGERS
                 | _UI_ANCHORS | set(_UI_LANGUAGES) | _CUSTOMER_WORDS | _ADD_CUSTOMER_VERBS | {"zara", "mujhe", "ab"}
                 | _CSV_WORDS | _PIN_CHANGE | _OFFER_WORDS | _BROADCAST_VERBS | set(_FESTIVALS)
                 | STOCK_SET_VERBS | _STOCK_STOP | {"pin", "stock", "khatam", "tracking", "low", "kam",
                                                    "weekend"})


def detect_command(tokens: list[str]) -> tuple[str, dict] | None:
    """Return (intent, payload) for app-control speech, else None."""
    words = [t for t in tokens if t != ","]
    present = set(words)
    if not present:
        return None

    # The Shop PIN can never be changed by voice. Checked first so digits are never read as money.
    if "pin" in present and (present & _PIN_CHANGE or any(re.fullmatch(r"\d{4}", t) for t in words)):
        return "pin_change_blocked", {}

    screen_languages = {_UI_LANGUAGES[t] for t in present if t in _UI_LANGUAGES}
    if (len(screen_languages) == 1 and present & _UI_ANCHORS
            and present <= _UI_ANCHORS | set(_UI_LANGUAGES) | _UI_FILLERS):
        return "change_ui_language", {"ui_language": screen_languages.pop()}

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

    if (present & _CUSTOMER_WORDS and present & _ADD_CUSTOMER_VERBS
            and present <= _CUSTOMER_WORDS | _ADD_CUSTOMER_VERBS | _ADD_CUSTOMER_FILLERS):
        return "add_customer", {}

    if present & _CSV_ANCHORS and present <= _CSV_WORDS:
        return "export_csv", {}
    return None


# ---------------------------------------------------------------- hands-free yes / no

_STRONG_YES = {"haan", "ha", "han", "haa", "haanji", "yes", "yeah", "yep", "yup", "confirm", "aamaa", "aama",
               "aam"}
# "ji" alone is a polite yes; "nahi ji" stays a no because "ji" is not a strong yes.
_YES = _STRONG_YES | {"likh", "likho", "likhdo", "save", "ok", "okay", "sahi", "theek", "thik", "seri",
                      "pakka", "done", "ji", "sure"}
_NO = {"nahi", "nahin", "nai", "no", "not", "dont", "don", "cancel", "mat", "rehne", "vendam", "ruko",
       "stop", "illa", "chhodo", "chodo"}
NEGATIONS = frozenset(_NO)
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
        if result.get("live_limit_reached"):
            return "Today's live voice limit is reached. Tap the mic again, or type."
        if "Kis customer" in result["prompt"]:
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
    if intent == "add_customer":
        name = result["new_customer_name"]
        return f"Adding {name}." if name else "Say the customer's name."
    if intent == "pin_change_blocked":
        return "The PIN cannot be changed by voice. Please change it in Settings."
    if intent in ("stock_add", "stock_set", "stock_untrack", "low_stock_query", "stock_unclear",
                  "broadcast_offer"):
        return result["speech_en"]
    if intent == "undo":
        return "Undoing the last entry." if result["undo_group_id"] else "There is no recent entry to undo."
    if intent in ("confirm", "cancel"):
        return "Okay." if intent == "confirm" else "Cancelled."
    if intent == "summary_query" and status == "answer" and result.get("answer_language") == "en-IN":
        return re.sub(r"₹\s?([\d,]+(?:\.\d+)?)", r"\1 rupees", result["prompt"]).replace("—", ",")
    return None  # e.g. business Q&A: keep the grounded Hinglish answer


# Said after "Confirm karein?", in the reply language, before the app listens for the answer.
YES_NO_HINT = {
    "hi-IN": "Haan ya nahi boliye.",
    "en-IN": "Say yes or no.",
    "ta-IN": "ஆம் அல்லது இல்லை சொல்லுங்கள்.",
}


def speech_text(result: dict, reply_language: str) -> str:
    """What to read aloud. Tamil has no translated phrasing yet, so it uses English, with the
    yes / no hint in Tamil."""
    text = _speech(result, reply_language)
    if result["status"] == "ready":
        text = f"{text} {YES_NO_HINT.get(reply_language, YES_NO_HINT['hi-IN'])}"
    return text


def _speech(result: dict, reply_language: str) -> str:
    if result["intent"] == "change_ui_language" and result["status"] == "action":
        return result["prompt"]  # already written in the newly chosen language
    if reply_language != "hi-IN":
        english = _english_speech(result)
        if english:
            return english
    if result["intent"] == "send_reminder" and result.get("reminder") and result["reminder"]["wa_link"]:
        return f"{result['customer']['name']} ka reminder tayyar hai."
    return _hinglish_speech(result["prompt"])
