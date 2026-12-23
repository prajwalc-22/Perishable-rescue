"""End-to-end scenario runner and the narrated demo."""
from __future__ import annotations

from rich import box
from rich.table import Table

from db.setup import get_dsn, reseed, reset_database
from engine import store
from engine.matcher import build_plan

from . import dashboard as ui


def rescue_pass(dsn: str, conn, *, strategy="knapsack_edf", capacity=60, trips=2, commit=True):
    """Read the trigger-filled queue, plan, and (optionally) commit transfers."""
    graph = store.load_graph(conn)
    plan = build_plan(store.load_surpluses(conn), store.load_deficits(conn), graph,
                      van_capacity=capacity, trips_per_source=trips, strategy=strategy)
    results = store.dispatch_plan(dsn, plan) if commit else []
    conn.commit()                                    # end the read snapshot
    return plan, results


def totals(conn, since) -> dict:
    r = conn.execute("""
        SELECT COALESCE(SUM(quantity) FILTER (WHERE action = 'wasted'     AND sim_time > %s), 0) AS wasted,
               COALESCE(SUM(quantity) FILTER (WHERE action = 'dispatched'), 0)                   AS rescued,
               COUNT(*) FILTER (WHERE action = 'rejected')                                       AS rejected
          FROM transfer_logs""", (since,)).fetchone()
    return {k: int(v) for k, v in r.items()}


def run_scenario(dsn: str, *, rescue: bool, days: int = 14, strategy="knapsack_edf", capacity=60, trips=2,
                 on_day=None) -> dict:
    """Run `days` simulated days, rescuing every morning when `rescue` is true."""
    reseed(dsn)
    conn = store.connect(dsn)
    start = store.sim_now(conn)
    rows = []
    for day in range(0, days + 1):
        if day:
            store.advance_clock(conn, 1)
        planned = rescued = 0
        if rescue:
            plan, results = rescue_pass(dsn, conn, strategy=strategy, capacity=capacity, trips=trips)
            planned = plan.at_risk_units
            rescued = sum(r.lot.qty for r in results if r.ok)
        t = totals(conn, start)
        rows.append({"day": day, "at_risk": planned, "rescued_today": rescued,
                     "rescued_total": t["rescued"], "wasted_total": t["wasted"]})
        if on_day:
            on_day(day, rows[-1])
    store.refresh_summary(conn)
    final = totals(conn, start)
    conn.close()
    return {"rows": rows, **final}


def narrated_demo(pause: bool = False, days: int = 14) -> None:
    dsn = get_dsn()
    c = ui.console

    def wait():
        if pause:
            input("\n  [Enter] to continue ")

    ui.title("1. Fresh database: schema, trigger, seed data")
    summary = reset_database(dsn)
    conn = store.connect(dsn, autocommit=True)     # no open transaction: later resets must not block
    names = store.clinic_names(conn)
    c.print(f"Loaded {summary['clinics']} clinics, {summary['edges']} directed road links, "
            f"{summary['drugs']} drugs, {summary['batches']} batches.")
    c.print(ui.header(conn))
    c.print("No application code flagged these batches: the PL/pgSQL trigger queued them on INSERT.")
    c.print(ui.flagged_table(conn))
    wait()

    ui.title("2. Rescue plan (Dijkstra routes + greedy EDF + van loading)")
    graph, sp, df = store.load_graph(conn), store.load_surpluses(conn), store.load_deficits(conn)
    c.print(ui.strategy_table(sp, df, graph, capacity=40, trips=1))
    plan, results = rescue_pass(dsn, conn, commit=False)
    ui.plan_view(plan, names)
    wait()

    ui.title("3. Commit transfers atomically (row locks, no double allocation)")
    plan, results = rescue_pass(dsn, conn)
    c.print(ui.results_line(results))
    bad = conn.execute("SELECT count(*) AS n FROM batches WHERE quantity < 0").fetchone()["n"]
    c.print(f"Batches with negative stock: [bold]{bad}[/]")
    wait()

    ui.title(f"4. Run {days} simulated days with a rescue pass every morning")
    table = Table(box=box.SIMPLE_HEAD, header_style="bold")
    for col in ("Day", "Queue at-risk", "Rescued today", "Rescued total", "Wasted total"):
        table.add_column(col, justify="right")
    result = run_scenario(dsn, rescue=True, days=days)
    for r in result["rows"]:
        table.add_row(str(r["day"]), str(r["at_risk"]), str(r["rescued_today"]),
                      str(r["rescued_total"]), str(r["wasted_total"]))
    c.print(table)
    conn = store.connect(dsn, autocommit=True)
    c.print(ui.waste_table(conn))
    conn.close()
    wait()

    ui.title("5. Same city, same stock, no rescue")
    base = run_scenario(dsn, rescue=False, days=days)
    w0, w1 = base["wasted"], result["wasted"]
    # base ran after `result`, so reseed() below restores the demo state
    cut = 100 * (w0 - w1) / w0 if w0 else 0.0
    res = Table(box=box.SIMPLE_HEAD, header_style="bold")
    for col in ("", "Units wasted", "Units rescued"):
        res.add_column(col, justify="right" if col else "left")
    res.add_row("Without rescue", str(w0), "0")
    res.add_row("With rescue", str(w1), str(result["rescued"]))
    c.print(res)
    c.print(f"[bold green]Waste reduced by {cut:.0f}%[/] over {days} simulated days "
            f"({w0} -> {w1} units) on this synthetic network.")
    reseed(dsn)
