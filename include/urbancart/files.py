from __future__ import annotations

import csv
import datetime as dt
import re
from pathlib import Path


def list_sales_files(
    landing_dir,
    business_date: dt.date
) -> dict[str, Path]:
    """
    T1.

    Find valid sales files for a business day.

    Rules:
    - <store_id>.csv is version 1.
    - <store_id>_v<N>.csv is version N.
    - Highest version wins.
    - Ignore empty files.
    - Ignore .part and unrelated files.
    - Store IDs are returned in uppercase.
    """

    landing_dir = Path(landing_dir)

    day_dir = (
        landing_dir
        / "sales"
        / business_date.isoformat()
    )

    if not day_dir.is_dir():
        return {}

    pattern = re.compile(
        r"^(?P<store>.+?)(?:_v(?P<version>\d+))?\.csv$",
        re.IGNORECASE
    )

    selected = {}

    for path in day_dir.iterdir():

        if not path.is_file():
            continue

        match = pattern.fullmatch(path.name)

        if not match:
            continue

        if path.stat().st_size == 0:
            continue

        store_id = match.group("store").upper()

        version_text = match.group("version")

        version = (
            int(version_text)
            if version_text is not None
            else 1
        )

        if store_id not in selected:

            selected[store_id] = (version, path)

        else:

            current_version, current_path = selected[store_id]

            if version > current_version:

                selected[store_id] = (version, path)

            elif version == current_version:

                if path.name < current_path.name:
                    selected[store_id] = (version, path)

    return {
        store_id: selected[store_id][1]
        for store_id in sorted(selected)
    }


def expected_stores(
    landing_dir,
    business_date: dt.date
) -> list[str]:
    """
    T2.

    Return sorted IDs of stores open on the business date.

    A store is expected when:

        opened_on <= business_date

    and:

        closed_on is empty OR business_date < closed_on
    """

    landing_dir = Path(landing_dir)

    stores_file = landing_dir / "stores.csv"

    if not stores_file.is_file():
        return []

    result = []

    with stores_file.open(
        "r",
        encoding="utf-8-sig",
        newline=""
    ) as file:

        reader = csv.DictReader(file)

        for row in reader:

            store_id = (
                row.get("store_id") or ""
            ).strip().upper()

            opened_text = (
                row.get("opened_on") or ""
            ).strip()

            closed_text = (
                row.get("closed_on") or ""
            ).strip()

            if not store_id or not opened_text:
                continue

            opened_on = dt.date.fromisoformat(
                opened_text
            )

            closed_on = (
                dt.date.fromisoformat(closed_text)
                if closed_text
                else None
            )

            is_open = (
                opened_on <= business_date
                and (
                    closed_on is None
                    or business_date < closed_on
                )
            )

            if is_open:
                result.append(store_id)

    return sorted(result)


def sales_ready(
    landing_dir,
    business_date: dt.date,
    min_share: float
) -> bool:
    """
    T2.

    Check whether enough expected stores have uploaded
    their sales files.

    Example:

        10 expected stores
        8 files received
        min_share = 0.8

        Result: True
    """

    expected = expected_stores(
        landing_dir,
        business_date
    )

    # If there are no expected stores, data is ready.
    if not expected:
        return True

    available = list_sales_files(
        landing_dir,
        business_date
    )

    arrived_count = sum(
        1
        for store_id in expected
        if store_id in available
    )

    received_share = arrived_count / len(expected)

    return received_share >= min_share