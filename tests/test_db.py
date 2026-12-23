import psycopg
import pytest

from cli.simulate import rescue_pass, run_scenario
from engine import store
from engine.models import Lot


def queue(db, batch_id):
    return db.execute("SELECT status, priority FROM urgent_transfers WHERE batch_id = %s", (batch_id,)).fetchone()


def new_batch(db, days, qty=10, no="T-1", drug="AS-SAL", clinic=8):
    return db.execute("""
        INSERT INTO batches (clinic_id, drug_code, batch_no, quantity, manufactured_at, expires_at)
        VALUES (%s, %s, %s, %s, app_now() - interval '200 days', app_now() + (%s * interval '1 day'))
        RETURNING batch_id""", (clinic, drug, no, qty, days)).fetchone()["batch_id"]


def test_seed_size_matches_the_plan(db):
    n = lambda t: db.execute(f"SELECT count(*) AS n FROM {t}").fetchone()["n"]
    assert n("clinics") == 15 and n("drugs") == 10
    assert n("road_edges") >= 25 and n("batches") >= 60


def test_every_batch_inside_the_window_is_queued_by_the_database(db):
    inside = db.execute("""SELECT count(*) AS n FROM batches WHERE quantity > 0
                              AND expires_at > app_now() AND expires_at <= app_now() + interval '7 days'""").fetchone()["n"]
    queued = db.execute("""SELECT count(*) AS n FROM urgent_transfers u JOIN batches b USING (batch_id)
                            WHERE u.status = 'pending'""").fetchone()["n"]
    missing = db.execute("""SELECT count(*) AS n FROM batches b WHERE b.quantity > 0 AND b.expires_at > app_now()
                               AND b.expires_at <= app_now() + interval '7 days'
                               AND NOT EXISTS (SELECT 1 FROM urgent_transfers u WHERE u.batch_id = b.batch_id)""").fetchone()["n"]
    assert inside > 0 and queued == inside and missing == 0


def test_trigger_flags_on_insert_with_priority_and_audit(db):
    b = new_batch(db, 2)
    assert dict(queue(db, b)) == {"status": "pending", "priority": 2}
    assert db.execute("SELECT count(*) AS n FROM transfer_logs WHERE batch_id = %s AND action = 'flagged'",
                      (b,)).fetchone()["n"] == 1
    assert queue(db, new_batch(db, 0.5, no="T-2"))["priority"] == 1


def test_trigger_ignores_distant_expiry_and_follows_updates(db):
    b = new_batch(db, 30)
    assert queue(db, b) is None
    db.execute("UPDATE batches SET expires_at = app_now() + interval '3 days' WHERE batch_id = %s", (b,))
    assert queue(db, b)["status"] == "pending"
    db.execute("UPDATE batches SET expires_at = app_now() + interval '30 days' WHERE batch_id = %s", (b,))
    assert queue(db, b) is None
    db.execute("UPDATE batches SET expires_at = app_now() + interval '3 days' WHERE batch_id = %s", (b,))
    db.execute("UPDATE batches SET quantity = 0 WHERE batch_id = %s", (b,))
    assert queue(db, b)["status"] == "resolved"


def test_trigger_is_idempotent(db):
    b = new_batch(db, 4)
    for q in (9, 8, 7):
        db.execute("UPDATE batches SET quantity = %s WHERE batch_id = %s", (q, b))
    assert db.execute("SELECT count(*) AS n FROM urgent_transfers WHERE batch_id = %s", (b,)).fetchone()["n"] == 1
    assert db.execute("SELECT count(*) AS n FROM transfer_logs WHERE batch_id = %s AND action = 'flagged'",
                      (b,)).fetchone()["n"] == 1


def test_sweep_catches_time_passing_without_any_row_change(db):
    b = new_batch(db, 9, qty=500, no="T-3")   # large enough that daily use cannot empty it
    assert queue(db, b) is None                       # 9 days out: not flagged yet
    db.execute("SELECT advance_clock(3)")             # no UPDATE on the row, the clock simply moves
    assert queue(db, b)["status"] == "pending"


def test_expired_stock_is_marked_and_wasted_exactly_once(db):
    b = new_batch(db, 1, qty=7, no="T-4")
    db.execute("SELECT advance_clock(3)")
    db.execute("SELECT * FROM refresh_urgent_transfers()")
    assert queue(db, b)["status"] == "expired"
    rows = db.execute("SELECT quantity FROM transfer_logs WHERE batch_id = %s AND action = 'wasted'", (b,)).fetchall()
    assert len(rows) == 1


def test_database_refuses_negative_stock_and_bad_dates(db):
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("UPDATE batches SET quantity = -1 WHERE batch_no = 'S1-INS-R'")
    with pytest.raises((psycopg.errors.CheckViolation, psycopg.errors.DataException)):   # CHECK or range column
        db.execute("""INSERT INTO batches (clinic_id, drug_code, batch_no, quantity, manufactured_at, expires_at)
                      VALUES (1, 'INS-R', 'BAD', 1, now(), now() - interval '1 day')""")


def test_surplus_view_is_consistent(db):
    rows = db.execute("SELECT quantity, consumable_qty, surplus_qty FROM v_batch_surplus").fetchall()
    assert rows and all(r["surplus_qty"] >= 0 and r["surplus_qty"] <= r["quantity"] for r in rows)
    assert db.execute("SELECT count(*) AS n FROM v_clinic_deficit WHERE deficit_qty > 0").fetchone()["n"] > 0
    store.refresh_summary(db)
    assert db.execute("SELECT count(*) AS n FROM v_clinic_waste_rank").fetchone()["n"] == 15


def test_dispatch_conserves_stock_and_queues_the_receiving_batch(db, dsn):
    plan, results = rescue_pass(dsn, db)
    assert results and all(r.ok for r in results)
    assert db.execute("SELECT count(*) AS n FROM batches WHERE quantity < 0").fetchone()["n"] == 0
    moved = sum(r.lot.qty for r in results)
    logged = db.execute("SELECT sum(quantity) AS q FROM transfer_logs WHERE action = 'dispatched'").fetchone()["q"]
    assert moved == logged == plan.rescued_units


def test_dispatch_rejects_when_stock_is_gone_and_logs_it(db, dsn):
    batch = db.execute("SELECT batch_id, quantity FROM batches WHERE batch_no = 'S6-AS-SAL'").fetchone()
    lot = Lot(batch["batch_id"], "AS-SAL", 10, 5, batch["quantity"] + 1, 16, [10, 5], 144.0, 3, 4, 480)
    res = store.dispatch_lot(dsn, lot)
    assert not res.ok and "units left" in res.reason
    assert db.execute("SELECT quantity FROM batches WHERE batch_id = %s", (batch["batch_id"],)).fetchone()["quantity"] == batch["quantity"]
    assert db.execute("SELECT count(*) AS n FROM transfer_logs WHERE action = 'rejected'").fetchone()["n"] == 1


def test_dispatch_rejects_a_lot_that_would_expire_in_transit(db, dsn):
    batch = db.execute("SELECT batch_id FROM batches WHERE batch_no = 'E2-EM-ADR'").fetchone()   # 24 h left
    lot = Lot(batch["batch_id"], "EM-ADR", 13, 5, 1, 24 * 60 + 5, [13, 5], 24.0, 1, 10, 9999)
    res = store.dispatch_lot(dsn, lot)
    assert not res.ok and "expire in transit" in res.reason


def test_rescue_cuts_waste_and_never_moves_rescued_stock_twice(dsn):
    base = run_scenario(dsn, rescue=False, days=8)
    resc = run_scenario(dsn, rescue=True, days=8)
    assert resc["wasted"] < base["wasted"] and resc["rescued"] > 0 and resc["rejected"] == 0
    conn = store.connect(dsn, autocommit=True)
    again = conn.execute("""SELECT count(*) AS n FROM transfer_logs d WHERE d.action = 'dispatched' AND EXISTS (
                SELECT 1 FROM transfer_logs e WHERE e.action = 'dispatched' AND e.to_clinic = d.from_clinic
                   AND e.drug_code = d.drug_code AND e.detail = d.detail AND e.sim_time <= d.sim_time)""").fetchone()["n"]
    conn.close()
    assert again == 0
