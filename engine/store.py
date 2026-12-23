"""PostgreSQL access (psycopg 3): loading planner inputs and atomic dispatch."""
from __future__ import annotations

from dataclasses import dataclass

import psycopg
from psycopg.rows import dict_row

from .graph import Graph
from .models import Deficit, Lot, Surplus


class DispatchRejected(Exception):
    """Raised inside a transaction to roll it back cleanly."""


@dataclass
class DispatchResult:
    lot: Lot
    ok: bool
    reason: str = ""


def connect(dsn: str, **kw) -> psycopg.Connection:
    return psycopg.connect(dsn, row_factory=dict_row, **kw)


# ---- reads -----------------------------------------------------------------
def sim_now(conn):
    return conn.execute("SELECT app_now() AS t").fetchone()["t"]


def load_graph(conn) -> Graph:
    g = Graph()
    for r in conn.execute("SELECT clinic_id FROM clinics"):
        g.add_node(r["clinic_id"])
    for r in conn.execute("SELECT from_clinic, to_clinic, transit_minutes FROM road_edges"):
        g.add_edge(r["from_clinic"], r["to_clinic"], r["transit_minutes"])
    return g


def clinic_names(conn) -> dict[int, str]:
    return {r["clinic_id"]: r["name"] for r in conn.execute("SELECT clinic_id, name FROM clinics")}


def load_surpluses(conn) -> list[Surplus]:
    """Only batches the trigger has queued as 'pending' are considered."""
    rows = conn.execute("""
        SELECT s.batch_id, s.clinic_id, s.drug_code, s.surplus_qty, s.hours_left AS hours,
               d.unit_volume, d.criticality, d.max_transit_minutes, d.requires_cold_chain, u.priority
          FROM v_batch_surplus s
          JOIN urgent_transfers u ON u.batch_id = s.batch_id AND u.status = 'pending'
          JOIN drugs d USING (drug_code)
         WHERE s.surplus_qty > 0
         ORDER BY s.hours_left, s.batch_id""").fetchall()
    return [Surplus(r["batch_id"], r["clinic_id"], r["drug_code"], r["surplus_qty"], float(r["hours"]),
                    r["unit_volume"], r["criticality"], r["max_transit_minutes"],
                    r["requires_cold_chain"], r["priority"]) for r in rows]


def load_deficits(conn) -> list[Deficit]:
    rows = conn.execute("""SELECT clinic_id, drug_code, deficit_qty, daily_consumption::float8 AS use
                             FROM v_clinic_deficit WHERE deficit_qty > 0""").fetchall()
    shelf: dict[tuple, list] = {}
    for r in conn.execute("""SELECT clinic_id, drug_code, hours_left, quantity - surplus_qty AS usable
                               FROM v_batch_surplus WHERE hours_left <= 14 * 24"""):
        shelf.setdefault((r["clinic_id"], r["drug_code"]), []).append((float(r["hours_left"]), r["usable"]))
    return [Deficit(r["clinic_id"], r["drug_code"], r["deficit_qty"], r["use"],
                    shelf.get((r["clinic_id"], r["drug_code"]), [])) for r in rows]


# ---- clock and sweeps ---------------------------------------------------------
def advance_clock(conn, days: int):
    t = conn.execute("SELECT advance_clock(%s) AS t", (days,)).fetchone()["t"]
    conn.commit()
    return t


def refresh_summary(conn) -> None:
    conn.execute("REFRESH MATERIALIZED VIEW clinic_waste_summary")
    conn.commit()


# ---- atomic dispatch ------------------------------------------------------------
def dispatch_lot(dsn: str, lot: Lot) -> DispatchResult:
    """Move a lot between clinics in one ACID transaction.

    The source row is locked with SELECT ... FOR UPDATE, so two dispatchers
    cannot both claim the same units; the loser re-reads the fresh quantity
    after the winner commits and is rolled back. CHECK (quantity >= 0) is the
    last line of defence.
    """
    reason = ""
    try:
        with connect(dsn) as conn:                       # commit on success, rollback on exception
            row = conn.execute("""
                SELECT quantity, batch_no, manufactured_at, expires_at,
                       EXTRACT(EPOCH FROM (expires_at - app_now())) / 60 AS minutes_left
                  FROM batches WHERE batch_id = %s FOR UPDATE""", (lot.batch_id,)).fetchone()
            if row is None:
                raise DispatchRejected("batch no longer exists")
            if row["quantity"] < lot.qty:
                raise DispatchRejected(f"only {row['quantity']} units left (another dispatcher got there first)")
            if float(row["minutes_left"]) <= lot.transit_minutes + lot.depart_offset_min:
                raise DispatchRejected("would expire in transit")
            conn.execute("UPDATE batches SET quantity = quantity - %s WHERE batch_id = %s",
                         (lot.qty, lot.batch_id))
            conn.execute("""
                INSERT INTO batches (clinic_id, drug_code, batch_no, quantity, manufactured_at, expires_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (clinic_id, drug_code, batch_no)
                DO UPDATE SET quantity = batches.quantity + EXCLUDED.quantity""",
                         (lot.dst, lot.drug_code, row["batch_no"], lot.qty,
                          row["manufactured_at"], row["expires_at"]))
            conn.execute("""
                INSERT INTO transfer_logs (batch_id, drug_code, from_clinic, to_clinic, quantity,
                                           action, transit_minutes, route, detail)
                VALUES (%s, %s, %s, %s, %s, 'dispatched', %s, %s, %s)""",
                         (lot.batch_id, lot.drug_code, lot.src, lot.dst, lot.qty, lot.transit_minutes,
                          " > ".join(map(str, lot.path)), f"batch {row['batch_no']}"))
        return DispatchResult(lot, True)
    except DispatchRejected as exc:
        reason = str(exc)
    except (psycopg.errors.CheckViolation, psycopg.errors.DeadlockDetected) as exc:
        reason = f"database rejected the transfer: {type(exc).__name__}"
    with connect(dsn) as conn:                           # audit the refusal in its own transaction
        conn.execute("""
            INSERT INTO transfer_logs (batch_id, drug_code, from_clinic, to_clinic, quantity, action, detail)
            VALUES (%s, %s, %s, %s, %s, 'rejected', %s)""",
                     (lot.batch_id, lot.drug_code, lot.src, lot.dst, lot.qty, reason))
    return DispatchResult(lot, False, reason)


def dispatch_plan(dsn: str, plan) -> list[DispatchResult]:
    return [dispatch_lot(dsn, lot) for trip in plan.trips for lot in trip.lots]
