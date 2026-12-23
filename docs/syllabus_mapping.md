# Syllabus mapping

## DSA

| Syllabus topic | Where it is used | File |
|---|---|---|
| Graph representation | Clinic road network as directed weighted adjacency lists | `engine/graph.py` |
| Shortest path: Dijkstra | Minimum-transit courier routes, cold-chain limit check | `engine/dijkstra.py` |
| Binary heaps | Priority queue inside Dijkstra (`heapq`, lazy deletion) | `engine/dijkstra.py` |
| Hashing, collision resolution, hash tables | `(drug, clinic)` index, djb2 hash, separate chaining, resizing | `engine/hashtable.py` |
| Greedy: activity selection / EDF | Tightest-deadline surplus claims scarce demand first; EDF first-fit van loading | `engine/edf.py`, `engine/matcher.py` |
| Dynamic programming: 0/1 knapsack | Choosing which boxes fit one van's cold-box | `engine/knapsack.py` |
| Amortized analysis | Hash table doubling keeps `put` O(1) amortised (measured in the benchmark) | `bench/bench.py` |
| Complexity (intro) | Floyd-Warshall used as an independent oracle in tests, compared with Dijkstra | `tests/test_dsa.py` |

## DBMS

| Syllabus topic | Where it is used | File |
|---|---|---|
| Database design, ER / EER | 7 tables plus a one-row clock; ER diagram | `db/schema.sql`, `docs/er_diagram.md` |
| Temporal databases | Valid-time intervals (`manufactured_at .. expires_at`, `tstzrange`), transaction-time audit (`logged_at`) | `db/schema.sql` |
| Active databases and triggers | `AFTER INSERT OR UPDATE` trigger fills `urgent_transfers`; sweep function for the passage of time | `db/triggers.sql` |
| Transactions, integrity constraints | `SELECT ... FOR UPDATE`, `CHECK (quantity >= 0)`, atomic dispatch with audit of refusals | `engine/store.py`, `tests/test_concurrency.py` |
| Query processing | `EXPLAIN (ANALYZE)` with partial and GiST indexes | `cli/db_demo.py` |
| Window queries | `SUM() OVER`, `RANK() OVER`, FEFO surplus with a window over the shelf | `db/views.sql` |
| Views, view materialization | `clinic_waste_summary` materialized view, refreshed on demand | `db/views.sql` |
