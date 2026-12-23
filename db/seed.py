"""Load the synthetic dataset into PostgreSQL."""
from __future__ import annotations

from .seed_data import CLOCK_START, build_dataset

DATA_TABLES = ("transfer_logs, urgent_transfers, batches, stock_policies, "
               "road_edges, drugs, clinics")


def seed(conn) -> dict:
    """Insert everything, then let the trigger sweep and the matview catch up."""
    data = build_dataset()
    with conn.cursor() as cur:
        cur.execute("SET LOCAL lock_timeout = '15s'")      # fail fast instead of hanging behind an open transaction
        cur.execute("TRUNCATE " + DATA_TABLES + " RESTART IDENTITY CASCADE")
        cur.execute("DELETE FROM sim_clock")
        cur.execute("INSERT INTO sim_clock (now_ts) VALUES (%s)", (CLOCK_START,))
        cur.executemany(
            "INSERT INTO clinics (clinic_id, name, kind, map_x, map_y) VALUES (%s,%s,%s,%s,%s)",
            data["clinics"])
        cur.execute("SELECT setval('clinics_clinic_id_seq', (SELECT max(clinic_id) FROM clinics))")
        cur.executemany(
            "INSERT INTO drugs (drug_code, name, category, requires_cold_chain, max_transit_minutes,"
            " unit_volume, criticality, shelf_life_days) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)",
            data["drugs"])
        cur.executemany(
            "INSERT INTO road_edges (from_clinic, to_clinic, transit_minutes) VALUES (%s,%s,%s)",
            data["edges"])
        cur.executemany(
            "INSERT INTO stock_policies (clinic_id, drug_code, min_level, daily_consumption)"
            " VALUES (%s,%s,%s,%s)", data["policies"])
        cur.executemany(
            "INSERT INTO batches (clinic_id, drug_code, batch_no, quantity, manufactured_at, expires_at)"
            " VALUES (%s,%s,%s,%s,%s,%s)", data["batches"])
        cur.execute("SELECT * FROM refresh_urgent_transfers()")
        cur.execute("REFRESH MATERIALIZED VIEW clinic_waste_summary")
    conn.commit()
    return {"clinics": len(data["clinics"]), "edges": len(data["edges"]),
            "drugs": len(data["drugs"]), "batches": len(data["batches"])}
