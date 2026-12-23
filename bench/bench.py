"""Benchmarks: python -m bench.bench   (writes docs/sample_output/bench.md)"""
from __future__ import annotations

import math
import random
import statistics
import time
from pathlib import Path

from cli.simulate import run_scenario
from db.seed_data import build_dataset, road_edges
from db.setup import get_dsn, reseed
from engine import store
from engine.dijkstra import dijkstra
from engine.graph import Graph
from engine.hashtable import ChainedHashTable
from engine.matcher import STRATEGIES, build_plan
from engine.models import Deficit, Surplus
from tests.test_dsa import floyd_warshall

OUT = Path(__file__).resolve().parent.parent / "docs" / "sample_output" / "bench.md"
lines: list[str] = []


def emit(text: str = "") -> None:
    print(text)
    lines.append(text)


def table(header: list[str], rows: list[list]) -> None:
    emit("| " + " | ".join(header) + " |")
    emit("|" + "|".join("---" for _ in header) + "|")
    for r in rows:
        emit("| " + " | ".join(str(x) for x in r) + " |")
    emit()


def timed(fn, repeat=3):
    best = math.inf
    for _ in range(repeat):
        t = time.perf_counter()
        out = fn()
        best = min(best, time.perf_counter() - t)
    return best, out


def random_graph(n: int, rng: random.Random) -> Graph:
    g = Graph()
    for i in range(n):
        g.add_node(i)
    for i in range(1, n):                         # spanning chain keeps it connected
        j = rng.randrange(i)
        w = rng.randint(3, 40)
        g.add_edge(i, j, w)
        g.add_edge(j, i, max(1, round(w * rng.uniform(0.9, 1.25))))
    for _ in range(n):                            # extra shortcuts
        a, b = rng.randrange(n), rng.randrange(n)
        if a != b:
            g.add_edge(a, b, rng.randint(3, 60))
    return g


def bench_shortest_paths() -> None:
    emit("## 1. Dijkstra (binary heap) vs Floyd-Warshall")
    emit("All-pairs distances; both methods must agree on every pair.\n")
    rng = random.Random(1)
    graphs = [("Clinic network (15 nodes)", Graph.from_edges(road_edges(), nodes=range(1, 16)))]
    graphs += [(f"Random graph ({n} nodes)", random_graph(n, rng)) for n in (60, 120, 200)]
    rows = []
    for name, g in graphs:
        nodes = g.nodes()
        t_d, dj = timed(lambda: {s: dijkstra(g, s)[0] for s in nodes}, repeat=2)
        t_f, fw = timed(lambda: floyd_warshall(g), repeat=1)
        bad = sum(1 for s in nodes for t in nodes if dj[s][t] != fw[s][t])
        rows.append([name, len(g.edges()), f"{t_d * 1000:.1f} ms", f"{t_f * 1000:.1f} ms",
                     f"{t_f / t_d:.1f}x", bad])
    table(["Graph", "Edges", "V x Dijkstra", "Floyd-Warshall", "FW slower by", "Mismatches"], rows)


def load_world(capacity_free=True):
    reseed(get_dsn())
    conn = store.connect(get_dsn(), autocommit=True)
    world = (store.load_graph(conn), store.load_surpluses(conn), store.load_deficits(conn))
    conn.close()
    return world


def bench_loading() -> None:
    emit("## 2. Van loading: 0/1 knapsack vs greedy baselines (seeded city)")
    emit("Clinical value = units x drug criticality. One trip per source clinic unless noted.\n")
    g, sp, df = load_world()
    rows = []
    for trips in (1, 2):
        for cap in (20, 30, 40, 60, 80):
            res = {s: build_plan(sp, df, g, van_capacity=cap, trips_per_source=trips, strategy=s) for s in STRATEGIES}
            k = res["knapsack"].rescued_value or 1
            rows.append([trips, cap] + [f"{res[s].rescued_units} / {res[s].rescued_value}" for s in STRATEGIES]
                        + [f"{100 * res['edf'].rescued_value / k:.0f}%", f"{100 * res['density'].rescued_value / k:.0f}%"])
    table(["Trips", "Cold-box", "Knapsack (units / value)", "Knapsack + deferral guard", "EDF first-fit",
           "Value density", "EDF vs knapsack", "Density vs knapsack"], rows)

    emit("### 200 random worlds (single trip, cold-box 25)\n")
    rng = random.Random(42)
    graph = Graph.from_edges(road_edges(), nodes=range(1, 16))
    codes = [("INS-R", 60, True, 1, 9), ("AB-CEF", 240, False, 1, 8), ("AS-SAL", 480, False, 3, 4)]
    ratios = {"edf": [], "density": []}
    strict = {"edf": 0, "density": 0}
    for _ in range(200):
        sp2 = [Surplus(i + 1, rng.randint(1, 15), c[0], rng.randint(5, 60), rng.uniform(6, 150), c[3], c[4], c[1], c[2])
               for i in range(rng.randint(3, 10)) for c in [rng.choice(codes)]]
        wanted = {(rng.randint(1, 15), rng.choice(codes)[0]) for _ in range(rng.randint(4, 14))}
        df2 = [Deficit(c, d, rng.randint(5, 50), rng.uniform(1, 12)) for c, d in sorted(wanted)]
        k = build_plan(sp2, df2, graph, van_capacity=25, trips_per_source=1, strategy="knapsack").rescued_value
        if k == 0:
            continue
        for s in ("edf", "density"):
            v = build_plan(sp2, df2, graph, van_capacity=25, trips_per_source=1, strategy=s).rescued_value
            ratios[s].append(v / k)
            strict[s] += v < k
    table(["Baseline", "Mean value vs knapsack", "Worst case", "Worlds where knapsack is strictly better"],
          [[s, f"{100 * statistics.mean(r):.1f}%", f"{100 * min(r):.0f}%", f"{strict[s]} of {len(r)}"]
           for s, r in ratios.items()])


def bench_hash() -> None:
    emit("## 3. Custom chained hash table")
    rows = []
    for n in (1_000, 10_000, 100_000):
        ht = ChainedHashTable()
        t_put, _ = timed(lambda: [ht.put((f"D{i % 50}", i), i) for i in range(n)], repeat=1)
        t_get, _ = timed(lambda: [ht.get((f"D{i % 50}", i)) for i in range(n)], repeat=1)
        s = ht.stats()
        rows.append([f"{n:,}", f"{t_put / n * 1e6:.2f} us", f"{t_get / n * 1e6:.2f} us", s["load_factor"],
                     s["longest_chain"], s["resizes"]])
    table(["Keys", "put (avg)", "get (avg)", "Load factor", "Longest chain", "Resizes"], rows)


def bench_waste() -> None:
    emit("## 4. Waste over 14 simulated days (same stock, same consumption)")
    dsn = get_dsn()
    base = run_scenario(dsn, rescue=False, days=14)
    rows = [["No rescue", "-", base["wasted"], 0, "-"]]
    for cap in (60, 30, 20):
        for strat in STRATEGIES:
            r = run_scenario(dsn, rescue=True, days=14, strategy=strat, capacity=cap)
            rows.append([f"Rescue ({strat})", cap, r["wasted"], r["rescued"],
                         f"{100 * (base['wasted'] - r['wasted']) / base['wasted']:.0f}%"])
    for strat, cap in ():
        r = run_scenario(dsn, rescue=True, days=14, strategy=strat, capacity=cap)
        rows.append([f"Rescue ({strat})", cap, r["wasted"], r["rescued"],
                     f"{100 * (base['wasted'] - r['wasted']) / base['wasted']:.0f}%"])
    table(["Run", "Cold-box", "Units wasted", "Units rescued", "Waste reduction"], rows)
    reseed(dsn)


if __name__ == "__main__":
    emit("# Benchmark results (synthetic data, single machine)\n")
    bench_shortest_paths()
    bench_loading()
    bench_hash()
    bench_waste()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n")
    print(f"\nSaved {OUT}")
