# Perishable Inventory Reallocation

Active temporal PostgreSQL + graph routing to rescue near-expiry medicines across a clinic network.

Clinics that are overstocked with a batch about to expire can send it to clinics that are short of the same drug.
A PL/pgSQL trigger spots at-risk batches inside the database. A Python engine then matches surplus to shortages,
routes each transfer with Dijkstra, loads vans with a 0/1 knapsack and commits the transfers atomically.

Everything runs locally on CPU. Data is synthetic (15 clinics, 48 directed road links, 10 drugs, 141 batches).

## Quick start

Requires Python 3.12+ and PostgreSQL 16 (any 14+ should work).

```bash
# PostgreSQL, if you do not have one running:
docker run --name pg -e POSTGRES_PASSWORD=postgres -p 5432:5432 -d postgres:16

pip install -r requirements.txt
python -m db.setup          # creates the database, schema, trigger, views and seed data
python cli.py simulate      # 2-3 minute narrated demo
```

Connection string: `DATABASE_URL` (default `postgresql://postgres:postgres@localhost:5432/perishable_rescue`). See `.env.example`.

## Commands

| Command | What it shows |
|---|---|
| `python cli.py simulate` | Whole story: trigger flags, rescue plan, atomic commit, 14 simulated days, with vs without rescue |
| `python cli.py db-demo` | Schema, trigger reacting to row changes, CHECK constraint, two dispatchers racing for one batch, window queries, query plan |
| `python cli.py visual-demo` | Records the 14-day scenario and writes `out/visual_demo.html`: a 6-step, side-by-side animated story (without rescue vs with the system) that opens in the browser. Takes about a minute; add `--no-open` to only write the file |
| `python cli.py export-graph` | Writes `out/graph.html`: clinic map, at-risk rings, rescue routes (one offline file, click a transfer to trace its route) |
| `python cli.py dashboard` | Batches flagged by the trigger, colour-coded by days left |
| `python cli.py rescue [--commit] [--strategy S] [--capacity N] [--trips N]` | Plan (dry run) or execute transfers |
| `python cli.py advance 3` | Move the simulated clock: consumption, expiry sweep, trigger flags |
| `python cli.py waste` | Materialized view refresh and waste ranking |
| `python cli.py interactive` | Menu-driven mode |

`make test`, `make demo`, `make dbdemo`, `make graph`, `make bench` do the same through Make.

## How it works

```text
PostgreSQL
 ├── clinics, drugs, road_edges, stock_policies
 ├── batches  (valid time: manufactured_at .. expires_at, CHECK quantity >= 0)
 │     └── trigger trg_flag_expiring_batch ──► urgent_transfers  (queue of batches inside the 7-day window)
 ├── refresh_urgent_transfers()  sweep, because a row trigger cannot see time pass
 ├── v_batch_surplus / v_clinic_deficit      window-function views (FEFO surplus, shortage vs minimum level)
 ├── clinic_waste_summary                    materialized view
 └── transfer_logs                           audit trail (valid + transaction time)
        │  psycopg 3, SELECT ... FOR UPDATE
        ▼
Python engine
 ├── ChainedHashTable  (drug, clinic) index, djb2 hash, separate chaining
 ├── Dijkstra          min-heap, minimum transit minutes + path
 ├── Greedy EDF        tightest deadline claims scarce demand first
 ├── Knapsack          which boxes fit one van's cold-box (several loading strategies)
 └── matcher           ties it together, never mutates its inputs
        ▼
Rich CLI + static HTML graph
```

**Planning rules** (all enforced by tests):

* a lot never exceeds the drug's cold-chain transit limit, and arrives before expiry (including when the van leaves late on trip 2);
* a lot is never larger than what the receiving clinic can consume before expiry, counting older stock it eats first (FEFO);
* a batch never ships more than its at-risk surplus, and a clinic never receives more than its shortage;
* a van never carries more than its cold-box volume.

## Results on the seeded data

Reproduce with `python cli.py simulate` and `python -m bench.bench` (full output in `docs/sample_output/`).

| Metric (from the plan) | Result |
|---|---|
| Trigger queues 100% of batches entering the 7-day window, no polling | 11 of 11 at seed, asserted in `tests/test_db.py`; the sweep covers batches that drift into the window as time passes |
| Dijkstra matches an independent method on all 15 nodes | 0 mismatches over all 210 ordered pairs against Floyd-Warshall; also checked against exhaustive path search on 60 random 7-node graphs |
| No batch spoils in transit | Rule tested on 160 randomised plans (40 worlds x 4 strategies) |
| No negative inventory under concurrency | 8 threads claim a 60-unit batch with 20 units each: exactly 3 commit, 5 roll back, 0 left, 0 negative, stock conserved |
| Rescue >= 85% of at-risk units | **Not met on this seed**: 296 of 377 units (78.5%) over 14 days |

**Why 78.5%, not 85%.** The seed deliberately contains stock that cannot be saved: 27 units of a cold-chain vaccine at a remote clinic
with no short clinic within the 45-minute limit, and 38 units of a drug nobody is short of. That is 65 of the 81 wasted units.
Of the stock that could be saved, 296 of 312 units (95%) were. If you want a headline at or above 85%, shrink the two `U1` / `U2` rows in
`db/seed_data.py`; they are there so the rescue rate is not trivially 100%.

**Waste with and without rescue** (same stock, same daily consumption, 14 simulated days, cold-box 60):

| Run | Units wasted | Units rescued |
|---|---|---|
| No rescue | 377 | 0 |
| Daily rescue pass | 81 | 296 (79% less waste) |

**Van loading: knapsack versus greedy.** The answer depends on what you measure, and the benchmark shows both sides:

* One trip, clinical value (units x criticality), cold-box 60: knapsack 1334, density greedy 1199 (90%), EDF first-fit 1046 (78%). Over 200 random worlds knapsack was strictly better in 61 (vs EDF) and 105 (vs density).
* But over a rolling 14-day run at a tight cold-box of 20, EDF first-fit wastes the fewest units (81), the value-only knapsack the most (99). Value-optimal loading can defer a lot whose deadline is close, and a day later fewer of its units are usable.
* `knapsack_edf` (default) adds a "units lost if deferred" term to the knapsack value. It recovers part of that gap (92 wasted at cold-box 20) while staying a knapsack. At the default cold-box 60 all strategies tie. Pick with `--strategy knapsack|knapsack_edf|edf|density`.

## Modelling choices and limits

Say these out loud in a viewing, they are what a reviewer will ask about.

* **Transfers are instantaneous.** Transit time is checked against shelf life and the cold-chain limit, but stock is not held "in transit".
* **One van per source clinic**, sequential trips (`--trips`), each lot checked on its own direct route. Multi-stop route sequencing (a vehicle routing problem) is out of scope.
* **Shortage** means stock below `min_level` after discounting stock that will expire unused. **Surplus** is the part of a batch the clinic cannot consume before expiry at its daily rate, oldest stock first.
* **Consumption is deterministic** (a fixed daily rate per clinic and drug) and there is no restocking, so shortages grow over a long run.
* **Expiry sweep:** a row trigger only fires when a row changes, so `refresh_urgent_transfers()` handles stock drifting into the window. Production would schedule it with `pg_cron`; the simulated clock calls it on every advance.
* Data is synthetic. Rates such as "79% less waste" describe this model, not real clinics.

## Tests

```bash
python -m pytest tests -q      # 69 tests, about 3 seconds
```

`tests/test_dsa.py` (algorithms and planner rules, no database), `tests/test_db.py` (trigger, sweep, constraints, views, dispatch, rescue run),
`tests/test_concurrency.py` (threaded dispatchers). DB tests use `perishable_rescue_test` and skip themselves if PostgreSQL is unreachable.

## Layout

```text
db/         schema.sql, triggers.sql, views.sql, seed_data.py (pure data), seed.py, setup.py
engine/     graph, dijkstra, hashtable, edf, knapsack, matcher, store (psycopg), models
cli/        main, dashboard, simulate, db_demo, export_graph      cli.py = entry point
templates/  graph.html (inline SVG, no external requests)
tests/      test_dsa, test_db, test_concurrency, conftest
bench/      bench.py
docs/       er_diagram.md, syllabus_mapping.md, sample_output/
```

See `docs/syllabus_mapping.md` for the DSA and DBMS syllabus topics and the file implementing each.

## Phase 2 ideas

Two-phase commit across several PostgreSQL nodes, a web dashboard on the same `engine/` package, multi-stop vehicle routing,
restocking and demand forecasting, `pg_cron` for the sweep, and real road travel times.
