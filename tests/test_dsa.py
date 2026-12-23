import itertools
import math
import random

import pytest

from db.seed_data import build_dataset, road_edges
from engine.dijkstra import dijkstra, reconstruct_path, shortest_path
from engine.edf import edf_first_fit, edf_sort, lot_feasible, usable_units
from engine.graph import Graph
from engine.hashtable import ChainedHashTable
from engine.knapsack import knapsack
from engine.matcher import STRATEGIES, build_plan
from engine.models import Deficit, Lot, Surplus


# ---------------------------------------------------------------- Dijkstra
def floyd_warshall(graph):
    nodes = graph.nodes()
    d = {u: {v: (0 if u == v else math.inf) for v in nodes} for u in nodes}
    for u, v, w in graph.edges():
        d[u][v] = min(d[u][v], w)
    for k in nodes:
        for i in nodes:
            for j in nodes:
                if d[i][k] + d[k][j] < d[i][j]:
                    d[i][j] = d[i][k] + d[k][j]
    return d


def exhaustive(graph, s, t):
    """Try every simple path (only feasible on very small graphs)."""
    best = math.inf

    def walk(u, cost, seen):
        nonlocal best
        if u == t:
            best = min(best, cost)
            return
        for v, w in graph.neighbors(u):
            if v not in seen:
                walk(v, cost + w, seen | {v})

    walk(s, 0, {s})
    return best


def seeded_graph():
    return Graph.from_edges(road_edges(), nodes=[c[0] for c in build_dataset()["clinics"]])


def test_dijkstra_matches_floyd_warshall_on_all_pairs_of_the_clinic_network():
    g = seeded_graph()
    ref = floyd_warshall(g)
    assert len(g) == 15
    for s in g.nodes():
        dist, _ = dijkstra(g, s)
        for t in g.nodes():
            assert dist[t] == ref[s][t], (s, t)


def test_dijkstra_matches_exhaustive_search_on_random_small_graphs():
    rng = random.Random(3)
    for _ in range(60):
        n = 7
        g = Graph()
        for i in range(n):
            g.add_node(i)
        for u, v in itertools.permutations(range(n), 2):
            if rng.random() < 0.35:
                g.add_edge(u, v, rng.randint(1, 20))
        for s, t in itertools.permutations(range(n), 2):
            assert shortest_path(g, s, t)[0] == exhaustive(g, s, t)


def test_paths_are_real_and_add_up():
    g = seeded_graph()
    weights = {(u, v): w for u, v, w in g.edges()}
    for s, t in [(7, 8), (14, 5), (3, 6)]:
        minutes, path = shortest_path(g, s, t)
        assert path[0] == s and path[-1] == t
        assert sum(weights[a, b] for a, b in zip(path, path[1:])) == minutes


def test_unreachable_and_invalid_input():
    g = Graph.from_edges([(1, 2, 5)], nodes=[3])
    assert shortest_path(g, 1, 3) == (math.inf, [])
    assert reconstruct_path({}, 1, 3) == []
    with pytest.raises(ValueError):
        g.add_edge(1, 3, -2)
    with pytest.raises(KeyError):
        dijkstra(g, 99)


# ---------------------------------------------------------------- hash table
def test_hash_table_behaves_like_a_dict_under_random_operations():
    rng = random.Random(11)
    ht, ref = ChainedHashTable(capacity=2), {}
    for _ in range(3000):
        key = (f"D{rng.randint(0, 40)}", rng.randint(1, 15))
        op = rng.random()
        if op < 0.6:
            val = rng.random()
            ht.put(key, val)
            ref[key] = val
        elif op < 0.8:
            assert ht.remove(key) == (ref.pop(key, None) is not None)
        else:
            assert ht.get(key) == ref.get(key)
            assert (key in ht) == (key in ref)
    assert len(ht) == len(ref)
    assert dict(ht.items()) == ref


def test_hash_table_resizes_and_reports_collisions():
    ht = ChainedHashTable(capacity=2)
    for i in range(200):
        ht.put(f"key{i}", i)
    s = ht.stats()
    assert s["resizes"] > 0 and s["load_factor"] <= 0.75
    assert s["size"] == 200
    assert all(ht.get(f"key{i}") == i for i in range(200))
    tiny = ChainedHashTable(capacity=2, max_load=100)       # never resizes -> forced collisions
    for i in range(10):
        tiny.put(i, i)
    assert tiny.stats()["collisions"] == 8 and tiny.stats()["longest_chain"] >= 5


def test_hash_table_append_and_tuple_keys():
    ht = ChainedHashTable()
    ht.append(("INS-R", 4), "a")
    ht.append(("INS-R", 4), "b")
    assert ht.get(("INS-R", 4)) == ["a", "b"] and ("INS-R", 5) not in ht
    assert ChainedHashTable.hash_key(("INS-R", 4)) == ChainedHashTable.hash_key(("INS-R", 4))


# ---------------------------------------------------------------- knapsack
def brute_knapsack(w, v, cap):
    best = 0
    for mask in range(1 << len(w)):
        tw = sum(w[i] for i in range(len(w)) if mask >> i & 1)
        if tw <= cap:
            best = max(best, sum(v[i] for i in range(len(w)) if mask >> i & 1))
    return best


def test_knapsack_is_optimal_against_brute_force():
    rng = random.Random(5)
    for _ in range(200):
        n = rng.randint(0, 9)
        w = [rng.randint(0, 12) for _ in range(n)]
        v = [rng.randint(0, 30) for _ in range(n)]
        cap = rng.randint(0, 30)
        best, chosen = knapsack(w, v, cap)
        assert best == brute_knapsack(w, v, cap)
        assert sum(w[i] for i in chosen) <= cap and sum(v[i] for i in chosen) == best


def test_knapsack_edge_cases():
    assert knapsack([], [], 10) == (0, [])
    assert knapsack([5], [9], 4) == (0, [])
    with pytest.raises(ValueError):
        knapsack([1], [1, 2], 3)


# ---------------------------------------------------------------- EDF helpers
def test_edf_order_and_feasibility():
    items = [("c", 30, 1), ("a", 10, 1), ("b", 10, 5)]
    assert [x[0] for x in edf_sort(items, lambda x: x[1], lambda x: -x[2])] == ["b", "a", "c"]
    assert lot_feasible(30, 0, 1, 60)              # 30 min transit, 60 min left
    assert not lot_feasible(30, 40, 1, 60)         # van leaves too late
    assert not lot_feasible(61, 0, 100, 60)        # cold-chain limit exceeded
    assert usable_units(4, 48, 0) == 8
    assert usable_units(4, 48, 0, ahead_units=5) == 3
    assert usable_units(4, 1, 120) == 0


def test_edf_first_fit_respects_capacity():
    lots = [Lot(i, "X", 1, 2, q, 10, [1, 2], h, 1, 5, 99) for i, (q, h) in enumerate([(10, 5), (8, 3), (7, 9)])]
    chosen = edf_first_fit(lots, 16)
    assert sum(l.weight for l in chosen) <= 16 and chosen[0].hours_to_expiry == 3


# ---------------------------------------------------------------- matcher
def random_world(seed):
    rng = random.Random(seed)
    g = seeded_graph()
    drugs = [("INS-R", 60, True, 1, 9), ("AB-CEF", 240, False, 1, 8), ("AS-SAL", 480, False, 3, 4)]
    surpluses, deficits = [], []
    for i in range(rng.randint(3, 10)):
        code, limit, cold, vol, crit = rng.choice(drugs)
        surpluses.append(Surplus(i + 1, rng.randint(1, 15), code, rng.randint(5, 60), rng.uniform(6, 150),
                                 vol, crit, limit, cold))
    wanted = set()                                       # (clinic, drug) is unique in the real schema
    for _ in range(rng.randint(4, 14)):
        wanted.add((rng.randint(1, 15), rng.choice(drugs)[0]))
    for clinic, code in sorted(wanted):
        deficits.append(Deficit(clinic, code, rng.randint(5, 50), rng.uniform(1, 12)))
    return g, surpluses, deficits


@pytest.mark.parametrize("seed", range(40))
def test_plans_never_break_the_rules(seed):
    g, sp, df = random_world(seed)
    for strategy in STRATEGIES:
        plan = build_plan(sp, df, g, van_capacity=30, trips_per_source=2, strategy=strategy)
        per_batch, per_dest = {}, {}
        for trip in plan.trips:
            assert trip.used <= trip.capacity
            for l in trip.lots:
                assert l.qty > 0 and l.src != l.dst
                assert l.transit_minutes <= l.max_transit_minutes                       # cold-chain limit
                assert l.depart_offset_min + l.transit_minutes < l.hours_to_expiry * 60  # never spoils in transit
                per_batch[l.batch_id] = per_batch.get(l.batch_id, 0) + l.qty
                per_dest[l.drug_code, l.dst] = per_dest.get((l.drug_code, l.dst), 0) + l.qty
        for s in sp:
            assert per_batch.get(s.batch_id, 0) <= s.surplus_qty
        for d in df:
            assert per_dest.get((d.drug_code, d.clinic_id), 0) <= d.deficit_qty
        assert plan.rescued_units <= plan.at_risk_units


def test_planner_does_not_mutate_its_inputs():
    g, sp, df = random_world(1)
    before = [(d.clinic_id, d.remaining, d.planned) for d in df]
    build_plan(sp, df, g)
    assert before == [(d.clinic_id, d.remaining, d.planned) for d in df]


def test_knapsack_loading_never_loses_to_greedy_on_a_single_trip():
    wins = 0
    for seed in range(60):
        g, sp, df = random_world(seed)
        k = build_plan(sp, df, g, van_capacity=25, trips_per_source=1, strategy="knapsack")
        e = build_plan(sp, df, g, van_capacity=25, trips_per_source=1, strategy="edf")
        assert k.rescued_value >= e.rescued_value
        wins += k.rescued_value > e.rescued_value
    assert wins > 0                                     # and it does strictly better somewhere


def test_unreachable_demand_is_reported_not_scheduled():
    g = Graph.from_edges([(1, 2, 90)])                  # 90 min > 45 min cold-chain limit
    sp = [Surplus(1, 1, "VAC", 10, 100, 1, 6, 45, True)]
    df = [Deficit(2, "VAC", 10, 5)]
    plan = build_plan(sp, df, g)
    assert plan.rescued_units == 0 and "limit" in plan.unrescued[0].reason
