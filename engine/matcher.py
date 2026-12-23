"""Builds a rescue plan: EDF allocation -> Dijkstra routes -> van loading."""
from __future__ import annotations

import math
from dataclasses import replace

from .dijkstra import dijkstra, reconstruct_path
from .edf import density_first_fit, edf_first_fit, edf_sort, lot_feasible, usable_units
from .graph import Graph
from .hashtable import ChainedHashTable
from .knapsack import knapsack
from .models import Deficit, Lot, RescuePlan, Surplus, Trip, Unrescued

STRATEGIES = ("knapsack", "knapsack_edf", "edf", "density")
MUST_GO_BONUS = 1000     # deferral loss dominates plain value; plain value breaks ties


def units_lost_if_deferred(lot: Lot, next_chance_min: int) -> int:
    """Units of this lot that could no longer be rescued if it waits for the next chance
    (the next trip today, or tomorrow's run): the clinic burns through its shelf life meanwhile."""
    if not lot_feasible(lot.transit_minutes, next_chance_min, lot.hours_to_expiry, lot.max_transit_minutes):
        return lot.qty
    later = usable_units(lot.daily_use, lot.hours_to_expiry, next_chance_min + lot.transit_minutes, lot.ahead_units)
    return lot.qty - min(lot.qty, later)


def select_lots(lots: list[Lot], capacity: int, strategy: str, offset: int = 0,
                last_trip: bool = False) -> list[Lot]:
    """Choose which lots one van carries on one trip."""
    if strategy == "knapsack":
        _, idx = knapsack([l.weight for l in lots], [l.value for l in lots], capacity)
        return [lots[i] for i in idx]
    if strategy == "knapsack_edf":
        # Same DP, but a lot is also valued by what waiting would cost: units a later trip cannot save.
        next_chance = 24 * 60 if last_trip else offset + 2 * min(l.transit_minutes for l in lots)
        values = [l.value + MUST_GO_BONUS * l.criticality * units_lost_if_deferred(l, next_chance) for l in lots]
        _, idx = knapsack([l.weight for l in lots], values, capacity)
        return [lots[i] for i in idx]
    if strategy == "edf":
        return edf_first_fit(lots, capacity)
    if strategy == "density":
        return density_first_fit(lots, capacity)
    raise ValueError(f"unknown strategy {strategy!r}; choose from {STRATEGIES}")


def build_plan(surpluses: list[Surplus], deficits: list[Deficit], graph: Graph, *,
               van_capacity: int = 60, trips_per_source: int = 2,
               strategy: str = "knapsack_edf") -> RescuePlan:
    deficits = [replace(d) for d in deficits if d.deficit_qty > 0]   # never mutate the caller's data

    # 1. O(1) lookups keyed by (drug, clinic) -- custom chained hash table.
    at_risk_at = ChainedHashTable()          # (drug, clinic) -> [Surplus]
    for s in surpluses:
        at_risk_at.append((s.drug_code, s.clinic_id), s)
    shortage_by_drug = ChainedHashTable()    # drug -> [Deficit]
    for d in deficits:
        shortage_by_drug.append(d.drug_code, d)

    # 2. Greedy EDF: the batch closest to expiry claims scarce demand first.
    routes: dict[int, tuple[dict, dict]] = {}
    lots: list[Lot] = []
    unrescued: list[Unrescued] = []
    for s in edf_sort(surpluses, lambda x: x.hours_to_expiry, lambda x: -x.criticality):
        if s.clinic_id not in routes:
            routes[s.clinic_id] = dijkstra(graph, s.clinic_id)
        dist, prev = routes[s.clinic_id]

        wanting = [d for d in shortage_by_drug.get(s.drug_code, [])
                   if d.clinic_id != s.clinic_id and d.remaining > 0]
        reachable = []
        for d in wanting:
            if (s.drug_code, d.clinic_id) in at_risk_at:      # that clinic is drowning in it too
                continue
            minutes = dist.get(d.clinic_id, math.inf)
            if not math.isinf(minutes) and lot_feasible(minutes, 0, s.hours_to_expiry, s.max_transit_minutes):
                reachable.append((minutes, d))
        reachable.sort(key=lambda x: (x[0], x[1].clinic_id))

        left = s.surplus_qty
        max_units = max(1, van_capacity // s.unit_volume)      # one lot never exceeds a van load
        for minutes, d in reachable:
            if left <= 0:
                break
            # stock the clinic eats first: older shelf stock + lots already promised (EDF => they expire no later)
            ahead = d.planned + sum(q for h, q in d.shelf if h <= s.hours_to_expiry)
            qty = min(left, d.remaining, usable_units(d.daily_use, s.hours_to_expiry, minutes, ahead), max_units)
            if qty <= 0:
                continue
            lots.append(Lot(s.batch_id, s.drug_code, s.clinic_id, d.clinic_id, qty, int(minutes),
                            reconstruct_path(prev, s.clinic_id, d.clinic_id), s.hours_to_expiry,
                            s.unit_volume, s.criticality, s.max_transit_minutes,
                            daily_use=d.daily_use, ahead_units=ahead))
            d.remaining -= qty
            d.planned += qty
            left -= qty
        if left > 0:
            if not wanting:
                reason = "no other clinic is short of this drug"
            elif not reachable:
                reason = "short clinics are beyond the transit / cold-chain limit"
            else:
                reason = "demand already covered or clinics cannot use more before expiry"
            unrescued.append(Unrescued(s.batch_id, s.clinic_id, s.drug_code, left, reason))

    # 3. Load vans: each source clinic runs up to N sequential trips of limited cold-box volume.
    trips: list[Trip] = []
    by_src: dict[int, list[Lot]] = {}
    for lot in lots:
        by_src.setdefault(lot.src, []).append(lot)
    for src in sorted(by_src):
        pending, offset = by_src[src], 0
        for k in range(1, trips_per_source + 1):
            candidates, origin = [], {}
            for l in pending:
                if not lot_feasible(l.transit_minutes, offset, l.hours_to_expiry, l.max_transit_minutes):
                    continue
                # leaving later means arriving later: the clinic can use fewer units before expiry
                cap = usable_units(l.daily_use, l.hours_to_expiry, offset + l.transit_minutes, l.ahead_units)
                if cap <= 0:
                    continue
                cand = l if cap >= l.qty else replace(l, qty=cap)
                origin[id(cand)] = l
                candidates.append(cand)
            chosen = (select_lots(candidates, van_capacity, strategy, offset, last_trip=(k == trips_per_source))
                      if candidates else [])
            if not chosen:
                break
            for l in chosen:
                l.depart_offset_min = offset
                orig = origin[id(l)]
                if l.qty < orig.qty:
                    unrescued.append(Unrescued(orig.batch_id, orig.src, orig.drug_code, orig.qty - l.qty,
                                               "arrives too late for the clinic to use it all"))
            trips.append(Trip(src, k, offset, edf_sort(chosen, lambda l: l.hours_to_expiry), van_capacity))
            offset += 2 * max(l.transit_minutes for l in chosen)       # van must return before trip k+1
            chosen_origs = {id(origin[id(l)]) for l in chosen}
            pending = [l for l in pending if id(l) not in chosen_origs]
        for l in pending:
            unrescued.append(Unrescued(l.batch_id, l.src, l.drug_code, l.qty,
                                       "van capacity or deadline (not loaded in time)"))

    plan = RescuePlan(strategy, van_capacity, trips, unrescued,
                      at_risk_units=sum(s.surplus_qty for s in surpluses))
    plan.hash_stats = at_risk_at.stats()
    return plan
