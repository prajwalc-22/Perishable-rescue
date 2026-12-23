"""`db-demo`: shows the DBMS features live, without any typing."""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import psycopg
from rich import box
from rich.table import Table

from db.setup import get_dsn, reseed
from engine import store
from engine.models import Lot

from . import dashboard as ui


def _show(rows, title: str, cols: list[str]) -> None:
    t = Table(title=title, box=box.SIMPLE_HEAD, header_style="bold", title_justify="left")
    for c in cols:
        t.add_column(c)
    for r in rows:
        t.add_row(*[str(r[c]) for c in cols])
    ui.console.print(t)


def run() -> None:
    dsn = get_dsn()
    c = ui.console
    reseed(dsn)
    conn = store.connect(dsn)

    ui.title("1. Schema objects")
    _show(conn.execute("""
        SELECT t.table_name, (SELECT count(*) FROM information_schema.columns c
                               WHERE c.table_name = t.table_name AND c.table_schema = 'public') AS columns
          FROM information_schema.tables t
         WHERE t.table_schema = 'public' AND t.table_type = 'BASE TABLE' ORDER BY 1""").fetchall(),
          "Tables", ["table_name", "columns"])
    _show(conn.execute("""
        SELECT conrelid::regclass AS "table", conname, pg_get_constraintdef(oid) AS definition
          FROM pg_constraint WHERE contype = 'c' AND connamespace = 'public'::regnamespace ORDER BY 1, 2""").fetchall(),
          "CHECK constraints", ["table", "conname", "definition"])
    _show(conn.execute("""
        SELECT tgrelid::regclass AS "table", tgname AS trigger, pg_get_triggerdef(oid) AS definition
          FROM pg_trigger WHERE NOT tgisinternal""").fetchall(), "Triggers", ["table", "trigger", "definition"])

    ui.title("2. Active rule: the trigger reacts to row changes (all rolled back afterwards)")
    clinic = conn.execute("SELECT clinic_id FROM clinics WHERE name = 'Riverside PHC'").fetchone()["clinic_id"]

    def queue_state(batch_id: int) -> str:
        r = conn.execute("""SELECT status, priority, days_to_expiry FROM urgent_transfers
                             WHERE batch_id = %s""", (batch_id,)).fetchone()
        return "not in queue" if r is None else f"{r['status']}, priority {r['priority']}, {r['days_to_expiry']} days left"

    bid = conn.execute("""
        INSERT INTO batches (clinic_id, drug_code, batch_no, quantity, manufactured_at, expires_at)
        VALUES (%s, 'AS-SAL', 'DEMO-1', 20, app_now() - interval '300 days', app_now() + interval '5 days')
        RETURNING batch_id""", (clinic,)).fetchone()["batch_id"]
    c.print(f"INSERT a batch expiring in 5 days        -> [bold]{queue_state(bid)}[/]")
    conn.execute("UPDATE batches SET expires_at = app_now() + interval '30 days' WHERE batch_id = %s", (bid,))
    c.print(f"UPDATE expiry to 30 days                 -> [bold]{queue_state(bid)}[/]")
    conn.execute("UPDATE batches SET expires_at = app_now() + interval '2 days' WHERE batch_id = %s", (bid,))
    c.print(f"UPDATE expiry to 2 days                  -> [bold]{queue_state(bid)}[/]")
    conn.execute("UPDATE batches SET quantity = 0 WHERE batch_id = %s", (bid,))
    c.print(f"UPDATE quantity to 0 (fully used)        -> [bold]{queue_state(bid)}[/]")
    _show(conn.execute("""SELECT action, quantity, detail FROM transfer_logs WHERE batch_id = %s ORDER BY log_id""",
                       (bid,)).fetchall(), "Audit trail written by the trigger", ["action", "quantity", "detail"])
    conn.rollback()

    ui.title("3. Integrity: negative stock is impossible")
    try:
        conn.execute("UPDATE batches SET quantity = -5 WHERE batch_no = 'S1-INS-R'")
    except psycopg.errors.CheckViolation as exc:
        c.print(f"[red]Rejected by the database:[/] {str(exc).splitlines()[0]}")
    conn.rollback()

    ui.title("4. Concurrency: two dispatchers claim the same 60-unit batch at once")
    batch_id = conn.execute("SELECT batch_id FROM batches WHERE batch_no = 'S6-AS-SAL'").fetchone()["batch_id"]
    conn.rollback()

    def lot(dst: int, minutes: int) -> Lot:
        return Lot(batch_id, "AS-SAL", 10, dst, 40, minutes, [10, dst], 144.0, 3, 4, 480)

    barrier = threading.Barrier(2)

    def attempt(l: Lot):
        barrier.wait()
        return store.dispatch_lot(dsn, l)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(attempt, [lot(5, 16), lot(6, 25)]))
    for r in results:
        verdict = "[green]committed[/]" if r.ok else f"[red]rolled back[/] ({r.reason})"
        c.print(f"Move 40 units to clinic #{r.lot.dst}: {verdict}")
    left = conn.execute("SELECT quantity FROM batches WHERE batch_id = %s", (batch_id,)).fetchone()["quantity"]
    c.print(f"Units left in the source batch: [bold]{left}[/] (never negative, nothing double-allocated)")
    conn.rollback()

    ui.title("5. Window queries and the materialized view")
    _show(conn.execute("""SELECT clinic_name, drug_code, quantity, expires_at::date AS expires,
                                 cumulative_units_expiring AS running_total, expiry_rank
                            FROM v_expiry_exposure WHERE clinic_id = 1 ORDER BY expires_at, batch_id""").fetchall(),
          "SUM() OVER (PARTITION BY clinic ORDER BY expires_at): units expiring at Central City Hospital",
          ["clinic_name", "drug_code", "quantity", "expires", "running_total", "expiry_rank"])
    store.refresh_summary(conn)
    c.print(ui.waste_table(conn))

    ui.title("6. Query plan")
    conn.execute("SET LOCAL enable_seqscan = off")   # tiny tables: force the planner to show the index
    plan = conn.execute("""EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF, SUMMARY OFF)
                           SELECT batch_id FROM batches
                            WHERE quantity > 0 AND expires_at <= app_now() + interval '7 days'""").fetchall()
    for row in plan:
        c.print("  " + row["QUERY PLAN"])
    c.print("[dim]Sequential scans are disabled for this demo only; with 141 rows the planner normally prefers one.[/]")
    conn.rollback()
    conn.close()
    reseed(dsn)
    c.print("\n[dim]Demo data reset.[/]")
