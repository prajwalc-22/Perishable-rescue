"""Command-line entry point:  python cli.py <command>"""
from __future__ import annotations

import argparse

from rich.prompt import Prompt

from db.setup import get_dsn, reseed, reset_database
from engine import store
from engine.matcher import STRATEGIES

from . import dashboard as ui
from .simulate import narrated_demo, rescue_pass


def cmd_reset(args) -> None:
    ui.console.print(reset_database(get_dsn(), with_seed=not args.no_seed))


def cmd_dashboard(args) -> None:
    with store.connect(get_dsn()) as conn:
        ui.console.print(ui.header(conn))
        ui.console.print(ui.flagged_table(conn, only_surplus=not args.all))


def cmd_advance(args) -> None:
    with store.connect(get_dsn()) as conn:
        t = store.advance_clock(conn, args.days)
        ui.console.print(f"Clock is now [bold]{t:%a %d %b %Y %H:%M}[/] (stock consumed, expiry sweep run)")
        ui.console.print(ui.header(conn))
        ui.console.print(ui.flagged_table(conn))


def cmd_rescue(args) -> None:
    dsn = get_dsn()
    with store.connect(dsn) as conn:
        names = store.clinic_names(conn)
        plan, results = rescue_pass(dsn, conn, strategy=args.strategy, capacity=args.capacity,
                                    trips=args.trips, commit=args.commit)
        ui.plan_view(plan, names)
        if args.commit:
            ui.console.print(ui.results_line(results))
            for r in results:
                if not r.ok:
                    ui.console.print(f"[red]Rejected[/] {r.lot.qty} {r.lot.drug_code} -> #{r.lot.dst}: {r.reason}")
        else:
            ui.console.print("[dim]Dry run. Add --commit to execute these transfers.[/]")


def cmd_clinic(args) -> None:
    with store.connect(get_dsn()) as conn:
        rows = conn.execute("""
            SELECT b.drug_code, b.batch_no, b.quantity, b.expires_at::date AS expires,
                   COALESCE(s.surplus_qty, 0) AS at_risk
              FROM batches b LEFT JOIN v_batch_surplus s USING (batch_id)
             WHERE b.clinic_id = %s AND b.quantity > 0 ORDER BY b.expires_at LIMIT 25""", (args.id,)).fetchall()
        for r in rows:
            ui.console.print(f"{r['drug_code']:8} {r['batch_no']:18} qty {r['quantity']:>4}  "
                             f"expires {r['expires']}  at-risk {r['at_risk']}")


def cmd_waste(args) -> None:
    with store.connect(get_dsn()) as conn:
        store.refresh_summary(conn)
        ui.console.print(ui.waste_table(conn))


def cmd_simulate(args) -> None:
    narrated_demo(pause=args.pause, days=args.days)


def cmd_db_demo(args) -> None:
    from . import db_demo
    db_demo.run()


def cmd_export(args) -> None:
    from .export_graph import export
    path = export(args.out, capacity=args.capacity, trips=args.trips, strategy=args.strategy)
    ui.console.print(f"Wrote [bold]{path}[/]. Open it in any browser.")


def cmd_visual_demo(args) -> None:
    from .visual_demo import export, open_in_browser
    ui.console.print("Running the 14-day scenario twice (no rescue vs daily rescue) to record it...")
    path = export(args.out, days=args.days, capacity=args.capacity, trips=args.trips)
    ui.console.print(f"Wrote [bold]{path}[/]. Data reset to day 0.")
    if not args.no_open:
        open_in_browser(path)


def cmd_interactive(args) -> None:
    dsn = get_dsn()
    choices = {"1": "Dashboard", "2": "Plan rescue (dry run)", "3": "Commit rescue", "4": "Advance clock",
               "5": "Waste ranking", "6": "Export graph", "7": "Reset data", "q": "Quit"}
    while True:
        ui.console.print()
        for k, v in choices.items():
            ui.console.print(f"  [bold]{k}[/] {v}")
        pick = Prompt.ask("Choose", choices=list(choices), default="1")
        with store.connect(dsn) as conn:
            if pick == "q":
                return
            if pick == "1":
                ui.console.print(ui.header(conn)); ui.console.print(ui.flagged_table(conn))
            elif pick in ("2", "3"):
                plan, results = rescue_pass(dsn, conn, commit=pick == "3")
                ui.plan_view(plan, store.clinic_names(conn))
                if pick == "3":
                    ui.console.print(ui.results_line(results))
            elif pick == "4":
                days = int(Prompt.ask("Days to advance", default="1"))
                ui.console.print(f"Now {store.advance_clock(conn, days):%a %d %b %Y}")
                ui.console.print(ui.flagged_table(conn))
            elif pick == "5":
                store.refresh_summary(conn); ui.console.print(ui.waste_table(conn))
            elif pick == "6":
                from .export_graph import export
                ui.console.print(f"Wrote {export()}")
            elif pick == "7":
                reseed(dsn); ui.console.print("Data reset.")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="cli.py", description="Perishable inventory rescue engine")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        p = sub.add_parser(name, help=help_)
        p.set_defaults(fn=fn)
        return p

    p = add("reset", cmd_reset, "drop and recreate the database, then seed it")
    p.add_argument("--no-seed", action="store_true")
    p = add("dashboard", cmd_dashboard, "show batches flagged by the expiry trigger")
    p.add_argument("--all", action="store_true", help="include flagged batches with no surplus")
    p = add("advance", cmd_advance, "move the simulated clock forward")
    p.add_argument("days", type=int, nargs="?", default=1)
    for name, fn, help_ in (("rescue", cmd_rescue, "match surplus to shortages and route the transfers"),
                            ("export-graph", cmd_export, "write out/graph.html")):
        p = add(name, fn, help_)
        p.add_argument("--strategy", choices=STRATEGIES, default="knapsack_edf")
        p.add_argument("--capacity", type=int, default=60, help="cold-box volume per van")
        p.add_argument("--trips", type=int, default=2, help="trips per source clinic")
        if name == "rescue":
            p.add_argument("--commit", action="store_true", help="execute the transfers")
        else:
            p.add_argument("--out", default="out/graph.html")
    p = add("clinic", cmd_clinic, "show one clinic's stock")
    p.add_argument("id", type=int)
    add("waste", cmd_waste, "refresh and show the waste ranking")
    p = add("simulate", cmd_simulate, "narrated end-to-end demo")
    p.add_argument("--pause", action="store_true", help="wait for Enter between steps")
    p.add_argument("--days", type=int, default=14)
    p = add("visual-demo", cmd_visual_demo, "animated before/after story in the browser (out/visual_demo.html)")
    p.add_argument("--out", default="out/visual_demo.html")
    p.add_argument("--days", type=int, default=14)
    p.add_argument("--capacity", type=int, default=60)
    p.add_argument("--trips", type=int, default=2)
    p.add_argument("--no-open", action="store_true", help="only write the file")
    add("db-demo", cmd_db_demo, "show triggers, constraints, locking and window queries")
    add("interactive", cmd_interactive, "menu-driven mode")

    args = ap.parse_args(argv)
    args.fn(args)
