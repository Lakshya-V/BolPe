import re
from decimal import Decimal, InvalidOperation


_AMOUNT_PATTERN = re.compile(
    r"(?<!\w)(?:₹\s*)?(\d[\d,]*(?:\.\d{1,2})?)(?:\s*(?:rupees?|rs\.?|rupaye|rupee))?\b",
    re.IGNORECASE,
)
_IN_WORDS = (
    "received", "got", "earned", "income", "mila", "mili", "aaya", "aaye",
    "jama", "vasool", "vaanginen", "வரவு",
)
_OUT_WORDS = (
    "paid", "gave", "spent", "bought", "expense", "diya", "diye", "kharcha",
    "kharida", "bheja", "kuduthen", "செலவு",
)
_CORRECTION_WORDS = ("actually", "correction", "i mean", "nahi", "nahin", "illa", "matlab")


def parse_transaction(transcript: str) -> dict[str, object]:
    cleaned = " ".join(transcript.strip().split())
    lowered = cleaned.casefold()
    amounts = list(_AMOUNT_PATTERN.finditer(cleaned))
    correction = any(marker in lowered for marker in _CORRECTION_WORDS)
    selected = amounts[-1] if correction and amounts else (amounts[0] if amounts else None)

    amount_paise: int | None = None
    if selected:
        numeric = selected.group(1).replace(",", "")
        try:
            amount_paise = int(Decimal(numeric) * 100)
        except InvalidOperation:
            amount_paise = None

    is_income = any(word in lowered for word in _IN_WORDS)
    is_expense = any(word in lowered for word in _OUT_WORDS)
    direction = "in" if is_income and not is_expense else "out" if is_expense and not is_income else None
    needs_clarification = amount_paise is None or direction is None

    remove_count = len(amounts) if correction else (1 if amounts else 0)
    description = _AMOUNT_PATTERN.sub("", cleaned, count=remove_count)
    description = re.sub(r"\s+", " ", description).strip(" ,.-")
    if not description:
        description = "Voice khata entry"

    return {
        "transcript": cleaned,
        "direction": direction,
        "amount_paise": amount_paise,
        "description": description[:240],
        "needs_clarification": needs_clarification,
        "confirmation_prompt": "Confirm karein?",
    }
