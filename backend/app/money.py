"""Integer paise / milli-unit helpers. No floats touch stored money."""

import re
from decimal import ROUND_HALF_UP, Decimal

UNIT_LABEL = {"kg": "kg", "l": "litre", "pc": "pc"}


def to_paise(rupees: Decimal) -> int:
    return int((rupees * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def to_milli(quantity: Decimal) -> int:
    return int((quantity * 1000).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def line_amount(unit_paise: int, quantity_milli: int) -> int:
    """Price per unit × quantity, rounded half-up to whole paise."""
    return int((Decimal(unit_paise) * quantity_milli / 1000).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def format_rupees(paise: int) -> str:
    """Indian digit grouping, e.g. 131500 -> '₹1,315', 125050 -> '₹1,250.50'."""
    sign = "-" if paise < 0 else ""
    rupees, rem = divmod(abs(paise), 100)
    digits = str(rupees)
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join([*groups, tail])
    return f"{sign}₹{digits}" + (f".{rem:02d}" if rem else "")


def rupees_plain(paise: int) -> str:
    """CSV-friendly '-12.50' form."""
    sign = "-" if paise < 0 else ""
    rupees, rem = divmod(abs(paise), 100)
    return f"{sign}{rupees}.{rem:02d}"


def format_qty(quantity_milli: int) -> str:
    return format((Decimal(quantity_milli) / 1000).normalize(), "f")


def normalize_phone(raw: str) -> str:
    """Return digits-only Indian mobile with country code (e.g. '919876543210')."""
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10 and digits[0] in "6789":
        return "91" + digits
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return digits
    raise ValueError("Phone must be a 10-digit Indian mobile number")
