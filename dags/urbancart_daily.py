"""
UrbanCart daily sales pipeline (Week 3).

Every day at 06:00 Tashkent time, load yesterday's POS files
into the warehouse, check data quality, build the daily mart
and write the JSON report.
"""

from __future__ import annotations

import datetime as dt

import pendulum

from airflow.sdk import DAG, task
from airflow.providers.standard.sensors.python import PythonSensor


TZ = "Asia/Tashkent"


def get_business_date(logical_date):
    """Get yesterday's business date using the Airflow logical date."""
    return logical_date.in_timezone(TZ).date() - dt.timedelta(days=1)


with DAG(
    dag_id="urbancart_daily",
    description="UrbanCart daily retail sales pipeline",
    schedule="0 6 * * *",
    start_date=pendulum.datetime(2026, 12, 2, 0, 0, tz=TZ),
    end_date=pendulum.datetime(2026, 12, 15, 6, 0, tz=TZ),
    catchup=True,
    max_active_runs=1,
    default_args={
        "owner": "data-team",
        "retries": 2,
        "retry_delay": dt.timedelta(minutes=5),
    },
    tags=["urbancart"],
) as dag:

    def _sales_ready(**context):
        from airflow.sdk import Variable
        from urbancart.files import sales_ready

        logical_date = context["logical_date"]
        business_date = get_business_date(logical_date)

        landing_dir = Variable.get(
            "urbancart_landing_dir",
            default="/opt/airflow/data/landing",
        )

        min_share = float(
            Variable.get(
                "urbancart_min_store_share",
                default="0.8",
            )
        )

        return sales_ready(landing_dir, business_date, min_share)

    wait_for_sales = PythonSensor(
        task_id="wait_for_sales",
        python_callable=_sales_ready,
        mode="reschedule",
        poke_interval=600,
        timeout=10800,
    )

    @task(task_id="create_tables")
    def create_tables_task():
        from airflow.providers.postgres.hooks.postgres import PostgresHook
        from urbancart.warehouse import create_tables

        hook = PostgresHook(postgres_conn_id="urbancart_dw")
        conn = hook.get_conn()

        try:
            create_tables(conn)
        finally:
            conn.close()

    @task(task_id="load_sales")
    def load_sales_task():
        from airflow.sdk import Variable, get_current_context
        from airflow.providers.postgres.hooks.postgres import PostgresHook

        from urbancart import files, transform, warehouse

        context = get_current_context()
        business_date = get_business_date(context["logical_date"])

        landing_dir = Variable.get(
            "urbancart_landing_dir",
            default="/opt/airflow/data/landing",
        )

        available_files = files.list_sales_files(
            landing_dir,
            business_date,
        )

        expected = files.expected_stores(
            landing_dir,
            business_date,
        )

        catalog = transform.load_catalog(landing_dir)

        batches = {}

        for store_id, path in sorted(available_files.items()):
            if store_id in expected:
                batches[store_id] = transform.read_sales_file(
                    path,
                    business_date,
                    catalog,
                )

        hook = PostgresHook(postgres_conn_id="urbancart_dw")
        conn = hook.get_conn()

        try:
            warehouse.load_sales(conn, business_date, batches)
        finally:
            conn.close()

        return {
            "business_date": business_date.isoformat(),
            "stores_loaded": len(batches),
            "rows_loaded": sum(
                len(batch.rows) for batch in batches.values()
            ),
        }

    @task(task_id="check_quality", retries=0)
    def check_quality_task():
        from airflow.sdk import Variable, get_current_context
        from airflow.sdk.exceptions import AirflowFailException
        from airflow.providers.postgres.hooks.postgres import PostgresHook

        from urbancart.warehouse import check_quality

        context = get_current_context()
        business_date = get_business_date(context["logical_date"])

        max_reject_rate = float(
            Variable.get(
                "urbancart_max_reject_rate",
                default="0.05",
            )
        )

        hook = PostgresHook(postgres_conn_id="urbancart_dw")
        conn = hook.get_conn()

        try:
            problems = check_quality(
                conn,
                business_date,
                max_reject_rate,
            )
        finally:
            conn.close()

        if problems:
            raise AirflowFailException(
                "Data quality check failed: " + ", ".join(problems)
            )

        return {
            "business_date": business_date.isoformat(),
            "quality": "passed",
        }

    @task(task_id="build_daily_summary")
    def build_daily_summary_task():
        from airflow.sdk import get_current_context
        from airflow.providers.postgres.hooks.postgres import PostgresHook

        from urbancart.warehouse import build_daily_summary

        context = get_current_context()
        business_date = get_business_date(context["logical_date"])

        hook = PostgresHook(postgres_conn_id="urbancart_dw")
        conn = hook.get_conn()

        try:
            build_daily_summary(conn, business_date)
        finally:
            conn.close()

        return {
            "business_date": business_date.isoformat(),
            "summary": "built",
        }

    @task(task_id="write_report")
    def write_report_task():
        import json
        from pathlib import Path

        from airflow.sdk import Variable, get_current_context
        from airflow.providers.postgres.hooks.postgres import PostgresHook

        from urbancart import files, report

        context = get_current_context()
        business_date = get_business_date(context["logical_date"])

        landing_dir = Variable.get(
            "urbancart_landing_dir",
            default="/opt/airflow/data/landing",
        )

        reports_dir = Variable.get(
            "urbancart_reports_dir",
            default="/opt/airflow/reports",
        )

        expected = files.expected_stores(
            landing_dir,
            business_date,
        )

        available_files = files.list_sales_files(
            landing_dir,
            business_date,
        )

        hook = PostgresHook(postgres_conn_id="urbancart_dw")
        conn = hook.get_conn()

        try:
            result = report.build_report(
                conn,
                business_date,
                expected,
                available_files,
            )
        finally:
            conn.close()

        output_dir = Path(reports_dir)
        output_dir.mkdir(parents=True, exist_ok=True)

        output_file = output_dir / f"{business_date.isoformat()}.json"

        with output_file.open("w", encoding="utf-8") as file:
            json.dump(
                result,
                file,
                indent=2,
                ensure_ascii=False,
            )

        return str(output_file)

    create_tables = create_tables_task()
    load_sales = load_sales_task()
    quality = check_quality_task()
    summary = build_daily_summary_task()
    report = write_report_task()

    wait_for_sales >> load_sales
    create_tables >> load_sales

    load_sales >> quality
    quality >> summary
    summary >> report