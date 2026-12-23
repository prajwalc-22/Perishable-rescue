"""Rich terminal views."""
from __future__ import annotations

from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from engine.matcher import STRATEGIES, build_plan

console = Console()


def days_text(days: float) -> Text:
    style = "bold red" if days < 2 else "yellow" if days <= 7 else "green"
    return Text(f"{days:.1f} d", style=style)


def title(text: str) -> None:
    console.print()
    console.rule(f"[bold cyan]{text}")


def header(conn) -> Panel:
    now = conn.execute("SELECT app_now() AS t").fetchone()["t"]
    q = conn.execute("""
        SELECT count(*) FILTER (WHERE status = 'pending') AS pending,
               count(*) FILTER (WHERE status = 'expired') AS expired
          FROM urgent_transfers""").fetchone()
    risk = conn.execute("""
        SELECT COALESCE(SUM(surplus_qty), 0) AS units, COUNT(*) FILTER (WHERE surplus_qty > 0) AS batches
          FROM v_batch_surplus s JOIN urgent_transfers u USING (batch_id)
         WHERE u.status = 'pending'""").fetchone()
    body = (f"Simulated time [bold]{now:%a %d %b %Y %H:%M}[/]   |   "
            f"flagged batches [bold]{q['pending']}[/]   |   "
            f"at-risk surplus [bold yellow]{risk['units']} units[/] in {risk['batches']} batches   |   "
            f"expired on shelf [bold red]{q['expired']}[/]")
    return Panel(body, title="Perishable Inventory Rescue", border_style="cyan")


def flagged_table(conn, only_surplus: bool = True) -> Table:
    rows = conn.execute("""
        SELECT u.priority, c.name AS clinic, b.drug_code, b.batch_no, b.quantity,
               COALESCE(s.surplus_qty, 0) AS surplus, u.days_to_expiry::float8 AS days
          FROM urgent_transfers u
          JOIN batches b USING (batch_id)
          JOIN clinics c USING (clinic_id)
          LEFT JOIN v_batch_surplus s USING (batch_id)
         WHERE u.status = 'pending' AND (NOT %s OR COALESCE(s.surplus_qty, 0) > 0)
         ORDER BY u.days_to_expiry, b.batch_id""", (only_surplus,)).fetchall()
    t = Table(title="Flagged by the expiry trigger" + (" (with at-risk surplus)" if only_surplus else ""),
              box=box.SIMPLE_HEAD, header_style="bold")
    for col, just in [("Pri", "right"), ("Clinic", "left"), ("Drug", "left"), ("Batch", "left"),
                      ("Qty", "right"), ("At-risk", "right"), ("Expires in", "right")]:
        t.add_column(col, justify=just)
    for r in rows:
        t.add_row(str(r["priority"]), r["clinic"], r["drug_code"], r["batch_no"], str(r["quantity"]),
                  Text(str(r["surplus"]), style="yellow"), days_text(r["days"]))
    return t


def route_text(path: list[int]) -> str:
    return " > ".join(str(n) for n in path)


def plan_view(plan, names: dict[int, str]) -> None:
    for trip in plan.trips:
        t = Table(title=f"Van from #{trip.src} {names[trip.src]}  |  trip {trip.number}  |  "
                        f"leaves +{trip.start_offset_min} min  |  cold-box {trip.used}/{trip.capacity}",
                  box=box.SIMPLE_HEAD, title_justify="left", header_style="bold")
        for col, just in [("Drug", "left"), ("Qty", "right"), ("To", "left"), ("Route", "left"),
                          ("Transit", "right"), ("Limit", "right"), ("Slack at arrival", "right")]:
            t.add_column(col, justify=just)
        for l in trip.lots:
            slack = l.slack_hours / 24
            t.add_row(l.drug_code, str(l.qty), f"#{l.dst} {names[l.dst]}", route_text(l.path),
                      f"{l.transit_minutes} min", f"{l.max_transit_minutes} min", days_text(slack))
        console.print(t)
    if plan.unrescued:
        t = Table(title="Could not be rescued", box=box.SIMPLE_HEAD, title_justify="left", header_style="bold")
        for col in ("Clinic", "Drug", "Units", "Why"):
            t.add_column(col)
        for u in plan.unrescued:
            t.add_row(f"#{u.clinic_id} {names[u.clinic_id]}", u.drug_code, str(u.qty), u.reason)
        console.print(t)
    console.print(summary_panel(plan))


def summary_panel(plan) -> Panel:
    rate = plan.rescue_rate * 100
    colour = "green" if rate >= 85 else "yellow" if rate >= 60 else "red"
    body = (f"Strategy [bold]{plan.strategy}[/] | van cold-box {plan.van_capacity} | "
            f"rescued [bold {colour}]{plan.rescued_units}/{plan.at_risk_units} units ({rate:.0f}%)[/] | "
            f"clinical value {plan.rescued_value} | trips {len(plan.trips)}")
    return Panel(body, border_style=colour)


def strategy_table(surpluses, deficits, graph, capacity: int, trips: int) -> Table:
    t = Table(title=f"Van loading strategies (cold-box {capacity}, {trips} trip(s) per clinic)",
              box=box.SIMPLE_HEAD, header_style="bold")
    for col, just in [("Strategy", "left"), ("Units rescued", "right"), ("Clinical value", "right"),
                      ("vs knapsack", "right")]:
        t.add_column(col, justify=just)
    plans = {s: build_plan(surpluses, deficits, graph, van_capacity=capacity, trips_per_source=trips, strategy=s)
             for s in STRATEGIES}
    best = plans["knapsack"].rescued_value or 1
    labels = {"knapsack": "0/1 knapsack (value only)", "knapsack_edf": "0/1 knapsack + deferral guard",
              "edf": "Greedy EDF first-fit", "density": "Greedy value density"}
    for s in STRATEGIES:
        p = plans[s]
        t.add_row(labels[s], str(p.rescued_units), str(p.rescued_value), f"{100 * p.rescued_value / best:.0f}%")
    return t


def waste_table(conn) -> Table:
    rows = conn.execute("""
        SELECT waste_rank, name, kind, at_risk_units_7d, wasted_units, rescued_out_units, received_units,
               rescue_efficiency_pct FROM v_clinic_waste_rank
         ORDER BY waste_rank, name LIMIT 8""").fetchall()
    t = Table(title="Clinic waste ranking (materialized view + RANK() window)", box=box.SIMPLE_HEAD,
              header_style="bold")
    for col, just in [("#", "right"), ("Clinic", "left"), ("Type", "left"), ("At risk 7d", "right"),
                      ("Wasted", "right"), ("Sent out", "right"), ("Received", "right"), ("Rescue %", "right")]:
        t.add_column(col, justify=just)
    for r in rows:
        eff = "-" if r["rescue_efficiency_pct"] is None else f"{r['rescue_efficiency_pct']}"
        t.add_row(str(r["waste_rank"]), r["name"], r["kind"], str(r["at_risk_units_7d"]),
                  str(r["wasted_units"]), str(r["rescued_out_units"]), str(r["received_units"]), eff)
    return t


def results_line(results) -> str:
    ok = sum(r.ok for r in results)
    return f"[green]{ok} transfers committed[/], [red]{len(results) - ok} rejected[/]"
