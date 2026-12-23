import random
import threading
from concurrent.futures import ThreadPoolExecutor

from engine import store
from engine.models import Lot


def make_lot(batch_id, dst, qty):
    return Lot(batch_id, "AS-SAL", 10, dst, qty, 10, [10, dst], 144.0, 3, 4, 480)


def run_parallel(dsn, lots):
    barrier = threading.Barrier(len(lots))

    def go(lot):
        barrier.wait()                         # release every dispatcher at the same instant
        return store.dispatch_lot(dsn, lot)

    with ThreadPoolExecutor(len(lots)) as pool:
        return list(pool.map(go, lots))


def test_eight_dispatchers_race_for_one_batch_without_overselling(db, dsn):
    batch = db.execute("SELECT batch_id, quantity FROM batches WHERE batch_no = 'S6-AS-SAL'").fetchone()
    assert batch["quantity"] == 60
    dests = [4, 5, 6, 9, 4, 5, 6, 9]
    results = run_parallel(dsn, [make_lot(batch["batch_id"], d, 20) for d in dests])
    ok = [r for r in results if r.ok]
    assert len(ok) == 3                                                # 3 x 20 = 60, the rest must fail
    left = db.execute("SELECT quantity FROM batches WHERE batch_id = %s", (batch["batch_id"],)).fetchone()["quantity"]
    assert left == 0
    received = db.execute("""SELECT COALESCE(sum(quantity), 0) AS q FROM batches
                              WHERE batch_no = 'S6-AS-SAL' AND clinic_id <> 10""").fetchone()["q"]
    assert received == 60                                              # nothing lost, nothing duplicated
    assert db.execute("SELECT count(*) AS n FROM batches WHERE quantity < 0").fetchone()["n"] == 0
    assert db.execute("SELECT count(*) AS n FROM transfer_logs WHERE action = 'rejected'").fetchone()["n"] == 5


def test_many_random_transfers_conserve_total_stock(db, dsn):
    rng = random.Random(9)
    total_before = db.execute("SELECT sum(quantity) AS q FROM batches").fetchone()["q"]
    batches = db.execute("""SELECT batch_id, clinic_id, quantity FROM batches
                             WHERE quantity > 5 AND expires_at > app_now() + interval '5 days'
                             ORDER BY batch_id LIMIT 12""").fetchall()
    lots = []
    for b in batches:
        for _ in range(3):                                           # three competing claims per batch
            dst = rng.choice([c for c in range(1, 16) if c != b["clinic_id"]])
            lots.append(Lot(b["batch_id"], "AS-SAL", b["clinic_id"], dst, rng.randint(1, b["quantity"]),
                            10, [b["clinic_id"], dst], 2000.0, 1, 4, 480))
    # drug code in the lot must match the batch for the destination upsert
    for lot in lots:
        lot.drug_code = db.execute("SELECT drug_code FROM batches WHERE batch_id = %s", (lot.batch_id,)).fetchone()["drug_code"]
    rng.shuffle(lots)
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda l: store.dispatch_lot(dsn, l), lots))
    assert any(r.ok for r in results)
    assert db.execute("SELECT sum(quantity) AS q FROM batches").fetchone()["q"] == total_before
    assert db.execute("SELECT count(*) AS n FROM batches WHERE quantity < 0").fetchone()["n"] == 0
