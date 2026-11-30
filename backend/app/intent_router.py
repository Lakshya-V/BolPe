"""Live-mode intent routing: the LLM (sarvam-105b) leads, Python keeps the guard rails.

Order of authority:

1. Fast path, the LLM is not even asked: app commands that the parser recognises (navigation,
   screen language, voice, add customer, export, PIN, yes / no, undo), and any complete money
   entry (udhaar, payment, cash sale) or stock change it reads. The LLM could only agree with
   those, so asking would just add seconds and spend a call.
2. Everything else (business questions, reminders, offers, unclear or incomplete speech) goes
   to the LLM.
3. The LLM may choose the intent and reword the speech, but it can never supply money:
   amounts and quantities are computed by the parser, numbers must have been spoken, and a
   name heard by the parser is never narrowed or replaced by the LLM.
4. Stock changes save at once, so only the parser's reading of the original speech can make one.

Returns `(ParseResult, source)`, where source is the LLM model name or "deterministic".
Nothing here logs speech.
"""

from __future__ import annotations

from decimal import Decimal

from app import config, limits, metrics, voice_commands, voice_pipeline
from app.money import to_milli, to_paise
from app.voice_pipeline import LEDGER_INTENTS, ParseResult

DETERMINISTIC = "deterministic"
PRIORITY_INTENTS = frozenset({
    "navigate", "change_ui_language", "set_voice", "add_customer", "export_csv", "pin_change_blocked",
    "confirm", "cancel", "undo",
})
_STOCK_WRITES = frozenset({"stock_add", "stock_set", "stock_untrack"})
_FAMILIES = {
    "record_udhaar": {"credit_sale", "mixed_entry"},
    "record_payment": {"payment_received", "mixed_entry"},
    "record_cash": {"cash_sale"},
}
_TABS = {"home", "customers", "analytics", "settings"}


def complete_reading(parsed: ParseResult) -> bool:
    """A money entry with its lines, or a stock change: final without the LLM."""
    return (parsed.intent in LEDGER_INTENTS and bool(parsed.lines)) or parsed.intent in _STOCK_WRITES


def interpret(text: str, customers: list[dict], items: list[dict], confidence: float) -> tuple[ParseResult, str]:
    parsed = voice_pipeline.parse_utterance(text, customers, items, confidence)
    if (not text.strip() or parsed.confidence < limits.RETRY_CONFIDENCE or parsed.intent in PRIORITY_INTENTS
            or complete_reading(parsed)
            or "pin" in voice_pipeline.romanize(text)  # PIN talk is never sent to the LLM
            or not voice_pipeline.llm_available()):
        return parsed, DETERMINISTIC
    route = voice_pipeline.llm_route(text)
    if not route:
        return parsed, DETERMINISTIC
    routed = _apply(route, parsed, text, customers, items)
    if routed is None:
        metrics.incr("llm_routes_overruled")
        return parsed, DETERMINISTIC
    if parsed.intent == "unknown" and routed.intent != "unknown":
        metrics.incr("llm_rescues")
    return routed, config.LLM_MODEL


def _text_field(route: dict, key: str) -> str:
    value = route.get(key)
    return value.strip()[:300] if isinstance(value, str) else ""


def _apply(route: dict, parsed: ParseResult, text: str, customers: list[dict],
           items: list[dict]) -> ParseResult | None:
    """The result to use if the LLM's route is acceptable; None keeps the parser's result."""
    intent = _text_field(route, "intent")
    if complete_reading(parsed):  # `interpret` never asks then; kept as a guard for direct callers
        return parsed

    def command_result(command: tuple[str, dict]) -> ParseResult:
        return ParseResult(command[0], parsed.confidence, command=command[1])

    if intent == "navigate":
        tab = _text_field(route, "tab")
        return command_result(("navigate", {"tab": tab})) if tab in _TABS else None
    if intent == "change_ui_language":
        language = _text_field(route, "ui_language")
        if language not in voice_commands.UI_REPLIES:
            return None
        return command_result(("change_ui_language", {"ui_language": language}))
    if intent == "change_voice":
        changes = {}
        if _text_field(route, "voice_gender") in ("female", "male"):
            changes["voice_gender"] = _text_field(route, "voice_gender")
        if _text_field(route, "preferred_language") in ("auto", *voice_commands.LANGUAGES):
            changes["preferred_language"] = _text_field(route, "preferred_language")
        return command_result(("set_voice", changes)) if changes else None
    if intent == "add_customer":
        name = _spoken_name(_text_field(route, "customer_name"), text)
        return command_result(("add_customer", {"name": name} if name else {}))
    if intent == "stock_query":
        return ParseResult("low_stock_query", parsed.confidence)
    if intent == "stock_update":  # the parser could not read it safely, so change nothing
        return ParseResult("stock_unclear", parsed.confidence)

    command = _text_field(route, "command")
    rewritten = (voice_pipeline.parse_utterance(command, customers, items, parsed.confidence)
                 if command else None)

    if intent == "business_qa":
        if parsed.intent in ("balance_query", "summary_query"):
            return parsed
        if rewritten and rewritten.intent == "balance_query" and _same_people(parsed, rewritten, text, customers):
            return rewritten
        focus = voice_pipeline.summary_focus(voice_pipeline.romanize(command or text))
        return ParseResult("summary_query", parsed.confidence, focus=focus)
    if intent == "send_reminder":
        if parsed.intent == "send_reminder":
            return parsed
        if rewritten and rewritten.intent == "send_reminder" and _same_people(parsed, rewritten, text, customers):
            return rewritten
        return None
    if intent == "broadcast_offer":
        if parsed.intent == "broadcast_offer":
            return parsed
        if rewritten and rewritten.intent == "broadcast_offer":
            discount = (rewritten.command or {}).get("discount_text")
            if not discount or _digits(discount) <= _digits(text):
                return rewritten
        return None
    if intent in _FAMILIES:
        if (rewritten and rewritten.intent in _FAMILIES[intent] and rewritten.lines
                and _numbers_were_spoken(rewritten.lines, text, items)
                and (intent == "record_cash" or _same_people(parsed, rewritten, text, customers))):
            return rewritten
        return None
    return None


def _digits(text: str) -> set[str]:
    return {token for token in voice_pipeline.romanize(text) if token.isdigit()}


def _spoken_values(text: str, items: list[dict]) -> list[Decimal]:
    """Every number actually said, read the same way the parser reads it."""
    tokens = voice_pipeline.romanize(text)
    aliases = {a.strip().lower() for i in items for a in [i["name"], *(i.get("aliases") or "").split(",")]}

    def ok_after(j: int) -> bool:
        return j < len(tokens) and (tokens[j] in voice_pipeline._UNITS or tokens[j] in voice_pipeline._CURRENCY
                                    or tokens[j] in voice_pipeline._MULTIPLIERS or tokens[j] in aliases)

    values, i = [], 0
    while i < len(tokens):
        value, j = voice_pipeline._read_number(tokens, i, ok_after)
        if value is None:
            i += 1
            continue
        factor = voice_pipeline._UNITS.get(tokens[j] if j < len(tokens) else "", (None, Decimal(1)))[1]
        values.append(value * factor)
        i = j
    return values


def _numbers_were_spoken(lines: list[dict], text: str, items: list[dict]) -> bool:
    """Each amount and quantity must match its own spoken number: none invented or reused."""
    unused = _spoken_values(text, items)
    for line in lines:
        for key, convert in (("quantity_milli", to_milli), ("amount_paise", to_paise)):
            if line[key] is None:
                continue
            match = next((v for v in unused if 0 <= v <= 10_000_000 and convert(v) == line[key]), None)
            if match is None:
                return False
            unused.remove(match)
    return True


def _spoken_name(name: str, text: str) -> str | None:
    """A new customer's name, only if it is a real name that was heard."""
    words = name.lower().split()
    if not words or len(name) > 60 or any(w in voice_pipeline._VOCAB or not voice_pipeline._name_like(w)
                                          for w in words):
        return None
    if text.isascii() and not set(words) <= set(voice_pipeline.romanize(text)):
        return None
    return " ".join(w.capitalize() if w.isascii() else w for w in name.split())


def _same_people(parsed: ParseResult, rewritten: ParseResult, text: str, customers: list[dict]) -> bool:
    """Keep the parser's candidates, so the LLM can't turn "Ramesh" into one particular Ramesh.

    Mutates `rewritten` to carry them. When the parser matched nobody, the LLM's customer is
    accepted only if the name was heard (or the speech is in a script the parser can't match).
    """
    if parsed.customer_ids:
        if not set(rewritten.customer_ids) <= set(parsed.customer_ids):
            return False
        rewritten.customer_ids = list(parsed.customer_ids)
        rewritten.new_customer_name = None
        return True
    if not text.isascii():
        return True
    heard = set(voice_pipeline.romanize(text))
    if rewritten.customer_ids:
        names = [c["name"] for c in customers if c["id"] in rewritten.customer_ids]
        return all(set(name.lower().split()) & heard for name in names)
    return not rewritten.new_customer_name or set(rewritten.new_customer_name.lower().split()) <= heard
