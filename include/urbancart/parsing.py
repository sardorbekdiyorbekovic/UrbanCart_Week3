from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo


TZ = ZoneInfo("Asia/Tashkent")


def parse_sold_at(text: str) -> dt.datetime:
    """
    Parse a POS timestamp.

    Naive timestamps are treated as Tashkent local time.
    Aware timestamps are converted to Asia/Tashkent.
    """

    if not isinstance(text, str) or not text.strip():
        raise ValueError("Invalid timestamp")

    value = text.strip()

    try:
        # European format: 05.12.2026 14:40:47
        if re.fullmatch(
            r"\d{2}\.\d{2}\.\d{4} \d{2}:\d{2}:\d{2}",
            value
        ):
            parsed = dt.datetime.strptime(
                value,
                "%d.%m.%Y %H:%M:%S"
            )

        else:
            # ISO format: Z and explicit offsets are supported.
            iso_value = value

            if iso_value.endswith("Z") or iso_value.endswith("z"):
                iso_value = iso_value[:-1] + "+00:00"

            parsed = dt.datetime.fromisoformat(iso_value)

        # Naive datetime means Tashkent local time.
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=TZ)

        return parsed.astimezone(TZ)

    except (ValueError, OverflowError) as exc:
        raise ValueError(f"Invalid timestamp: {text}") from exc


def business_date_of(ts: dt.datetime) -> dt.date:
    """
    Business day runs from 04:00 until 03:59:59 next day.
    """

    if not isinstance(ts, dt.datetime):
        raise ValueError("Timestamp must be datetime")

    if ts.tzinfo is None:
        raise ValueError("Timestamp must be timezone-aware")

    tashkent_ts = ts.astimezone(TZ)

    return (tashkent_ts - dt.timedelta(hours=4)).date()


def parse_decimal(text: str) -> Decimal:
    """
    Parse a decimal number.

    Accepted:
        12500
        0.848
        0,848
        -2

    Rejected:
        1 000
        1,000.50
        abc
        -
        empty string
    """

    if not isinstance(text, str):
        raise ValueError("Value must be a string")

    value = text.strip()

    if not value:
        raise ValueError("Empty number")

    # Only digits, optional minus, and one decimal separator.
    if not re.fullmatch(r"-?\d+(?:[.,]\d+)?", value):
        raise ValueError(f"Invalid number: {text}")

    value = value.replace(",", ".")

    try:
        return Decimal(value)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid number: {text}") from exc


def parse_qty(text: str, unit: str) -> Decimal:
    """
    Quantity cannot be zero.
    pcs quantity must be a whole number.
    Negative quantity means refund.
    """

    qty = parse_decimal(text)

    if qty == 0:
        raise ValueError("Quantity cannot be zero")

    normalized_unit = unit.strip().lower()

    if normalized_unit == "pcs":
        if qty != qty.to_integral_value():
            raise ValueError("pcs quantity must be a whole number")

    elif normalized_unit != "kg":
        raise ValueError(f"Unknown unit: {unit}")

    return qty


def parse_price(text: str) -> Decimal:
    """
    Price must be greater than zero.
    """

    price = parse_decimal(text)

    if price <= 0:
        raise ValueError("Price must be greater than zero")

    return price


def parse_discount(text: str) -> Decimal:
    """
    Parse discount.

    Accepted:
        empty -> 0
        0.15 -> 0.15
        0,15 -> 0.15
        15% -> 0.15

    Must be >= 0 and < 1.
    """

    if not isinstance(text, str):
        raise ValueError("Discount must be a string")

    value = text.strip()

    if value == "":
        return Decimal("0")

    if value.endswith("%"):
        number = value[:-1].strip()
        discount = parse_decimal(number) / Decimal("100")
    else:
        discount = parse_decimal(value)

    if discount < 0 or discount >= 1:
        raise ValueError("Discount must be >= 0 and < 1")

    return discount