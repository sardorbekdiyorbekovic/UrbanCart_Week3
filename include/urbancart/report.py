from __future__ import annotations

import datetime as dt
from decimal import Decimal


def build_report(
    conn,
    business_date: dt.date,
    expected: list[str],
    files: dict,
) -> dict:
    """Build the daily JSON report from warehouse tables."""

    with conn.cursor() as cur:

        
        cur.execute(
            """
            SELECT
                store_id,
                COALESCE(SUM(rows_loaded), 0),
                COALESCE(SUM(rows_rejected), 0),
                COALESCE(SUM(duplicates), 0)
            FROM urbancart.load_audit
            WHERE business_date = %s
            GROUP BY store_id
            ORDER BY store_id
            """,
            (business_date,),
        )

        audit_rows = cur.fetchall()

        loaded_stores = sorted(row[0] for row in audit_rows)

        rows_loaded = sum(row[1] for row in audit_rows)
        rows_rejected = sum(row[2] for row in audit_rows)
        duplicates = sum(row[3] for row in audit_rows)

        
        cur.execute(
            """
            SELECT reason, COUNT(*)
            FROM urbancart.rejects
            WHERE business_date = %s
            GROUP BY reason
            ORDER BY reason
            """,
            (business_date,),
        )

        rejects_by_reason = {
            reason: count
            for reason, count in cur.fetchall()
        }

    
        cur.execute(
            """
            SELECT COALESCE(SUM(net_amount), 0)
            FROM urbancart.daily_store_sales
            WHERE business_date = %s
            """,
            (business_date,),
        )

        net_amount = cur.fetchone()[0] or Decimal("0")

   
    expected_stores = sorted(
        str(store).strip().upper()
        for store in expected
    )

    missing_stores = sorted(
        set(expected_stores) - set(loaded_stores)
    )

   
    ignored_files = sorted(
        path.name
        for store_id, path in files.items()
        if str(store_id).strip().upper() not in expected_stores
    )


    return {
        "business_date": business_date.isoformat(),
        "expected_stores": expected_stores,
        "loaded_stores": loaded_stores,
        "missing_stores": missing_stores,
        "ignored_files": ignored_files,
        "rows_loaded": rows_loaded,
        "rows_rejected": rows_rejected,
        "duplicates": duplicates,
        "rejects_by_reason": rejects_by_reason,
        "net_amount": format(net_amount, ".2f"),
    }