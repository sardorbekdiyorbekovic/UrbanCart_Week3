from __future__ import annotations

import csv
import datetime as dt
import re

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from . import parsing


@dataclass
class Batch:
    """The result of reading one POS file."""

    file_name: str
    rows: list[dict] = field(default_factory=list)
    rejects: list[tuple[int, str]] = field(default_factory=list)
    rows_read: int = 0
    duplicates: int = 0


def load_catalog(landing_dir) -> dict[str, str]:
    """Return SKU -> unit mapping."""

    with open(
        Path(landing_dir) / "catalog" / "products.csv",
        newline="",
        encoding="utf-8-sig"
    ) as f:

        return {
            re.sub(r"\s+", "", r["sku"]).upper(): r["unit"].strip()
            for r in csv.DictReader(f)
        }


def detect_delimiter(path: Path) -> str:
    """Detect comma or semicolon delimiter from the CSV header."""

    with path.open(
        "r",
        encoding="utf-8-sig",
        newline=""
    ) as f:

        header = f.readline()

    if not header:
        return ","

    try:
        dialect = csv.Sniffer().sniff(
            header,
            delimiters=",;"
        )
        return dialect.delimiter

    except csv.Error:
        if header.count(";") > header.count(","):
            return ";"

        return ","


def read_sales_file(
    path,
    business_date: dt.date,
    catalog: dict[str, str]
) -> Batch:
    """
    Read one POS sales file.

    Validation order:
    1. BAD_TIMESTAMP
    2. WRONG_DATE
    3. UNKNOWN_SKU
    4. BAD_QTY
    5. BAD_PRICE
    6. BAD_DISCOUNT

    Duplicate rule:
    - Only valid rows participate.
    - Key: (receipt_id, line_no).
    - Keep the first valid occurrence.
    """

    path = Path(path)

    batch = Batch(file_name=path.name)

    if not path.is_file():
        return batch

    delimiter = detect_delimiter(path)

    # Normalize catalog keys.
    normalized_catalog = {
        re.sub(r"\s+", "", str(sku)).upper(): unit
        for sku, unit in catalog.items()
    }

    seen = set()

    with path.open(
        "r",
        encoding="utf-8-sig",
        newline=""
    ) as f:

        reader = csv.DictReader(
            f,
            delimiter=delimiter
        )

        if reader.fieldnames is None:
            return batch

        # Remove accidental spaces from header names.
        reader.fieldnames = [
            name.strip() if name else ""
            for name in reader.fieldnames
        ]

        required_columns = {
            "receipt_id",
            "line_no",
            "sold_at",
            "sku",
            "qty",
            "unit_price",
            "discount",
            "payment"
        }

        if not required_columns.issubset(set(reader.fieldnames)):
            raise ValueError(
                f"Missing CSV columns in {path.name}"
            )

        for raw_row in reader:

            # Ignore completely empty lines.
            if not raw_row or all(
                value is None or not str(value).strip()
                for value in raw_row.values()
            ):
                continue

            batch.rows_read += 1

            line_number = reader.line_num

            row = {
                key: (value.strip() if value is not None else "")
                for key, value in raw_row.items()
                if key is not None
            }

            receipt_id = row.get("receipt_id", "")
            line_no_text = row.get("line_no", "")
            sold_at_text = row.get("sold_at", "")
            sku_text = row.get("sku", "")
            qty_text = row.get("qty", "")
            price_text = row.get("unit_price", "")
            discount_text = row.get("discount", "")
            payment = row.get("payment", "")

          
            try:
                sold_at = parsing.parse_sold_at(sold_at_text)

            except (ValueError, TypeError, OverflowError):
                batch.rejects.append(
                    (line_number, "BAD_TIMESTAMP")
                )
                continue

           
            try:
                actual_business_date = (
                    parsing.business_date_of(sold_at)
                )

            except (ValueError, TypeError, OverflowError):
                batch.rejects.append(
                    (line_number, "BAD_TIMESTAMP")
                )
                continue

            if actual_business_date != business_date:
                batch.rejects.append(
                    (line_number, "WRONG_DATE")
                )
                continue

          
            sku = re.sub(
                r"\s+",
                "",
                sku_text
            ).upper()

            if sku not in normalized_catalog:
                batch.rejects.append(
                    (line_number, "UNKNOWN_SKU")
                )
                continue

            unit = normalized_catalog[sku]

        
            try:
                qty = parsing.parse_qty(
                    qty_text,
                    unit
                )

            except (ValueError, TypeError, ArithmeticError):
                batch.rejects.append(
                    (line_number, "BAD_QTY")
                )
                continue

           
            try:
                unit_price = parsing.parse_price(
                    price_text
                )

            except (ValueError, TypeError, ArithmeticError):
                batch.rejects.append(
                    (line_number, "BAD_PRICE")
                )
                continue

            try:
                discount = parsing.parse_discount(
                    discount_text
                )

            except (ValueError, TypeError, ArithmeticError):
                batch.rejects.append(
                    (line_number, "BAD_DISCOUNT")
                )
                continue

           
            try:
                line_no = int(line_no_text)

            except (ValueError, TypeError):
                # line_no is expected to be an integer in the dataset.
                raise ValueError(
                    f"Invalid line_no at {path.name}:{line_number}"
                )

            duplicate_key = (
                receipt_id,
                line_no
            )

            if duplicate_key in seen:
                batch.duplicates += 1
                continue

            seen.add(duplicate_key)

          
            amount = (
                qty
                * unit_price
                * (Decimal("1") - discount)
            ).quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP
            )

            
            batch.rows.append({
                "receipt_id": receipt_id,
                "line_no": line_no,
                "sold_at": sold_at,
                "sku": sku,
                "qty": qty,
                "unit_price": unit_price,
                "discount": discount,
                "amount": amount,
                "payment": payment
            })

    return batch