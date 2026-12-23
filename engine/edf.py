"""Greedy Earliest-Deadline-First helpers (activity-selection style)."""
from __future__ import annotations

import math
from typing import Callable, Iterable, TypeVar

T = TypeVar("T")


def edf_sort(items: Iterable[T], deadline: Callable[[T], float],
             tiebreak: Callable[[T], float] = lambda _x: 0) -> list[T]:
    """Tightest deadline first; ties broken by the higher-priority item."""
    return sorted(items, key=lambda x: (deadline(x), tiebreak(x)))


def lot_feasible(transit_min: float, offset_min: float, hours_to_expiry: float,
                 max_transit_min: float) -> bool:
    """A lot can go if it respects the cold-chain limit and arrives before expiry."""
    return transit_min <= max_transit_min and offset_min + transit_min < hours_to_expiry * 60


def usable_units(daily_use: float, hours_to_expiry: float, arrival_min: float, ahead_units: int = 0) -> int:
    """Units a clinic can consume between arrival and expiry.

    Stock that expires earlier is used first (FEFO). It eats into the clinic's
    consumption before the lot arrives, and whatever is left over competes with
    the new lot afterwards.
    """
    arrival_h = arrival_min / 60
    hours_left = hours_to_expiry - arrival_h
    ahead_after_arrival = max(0.0, ahead_units - daily_use * arrival_h / 24)
    return max(0, math.floor(daily_use * hours_left / 24 - ahead_after_arrival))


def edf_first_fit(lots: list, capacity: int) -> list:
    """Baseline loader: walk lots in deadline order, take each one that still fits."""
    chosen, used = [], 0
    for lot in edf_sort(lots, lambda l: l.hours_to_expiry, lambda l: -l.value):
        if used + lot.weight <= capacity:
            chosen.append(lot)
            used += lot.weight
    return chosen


def density_first_fit(lots: list, capacity: int) -> list:
    """Baseline loader: highest value per volume first."""
    chosen, used = [], 0
    for lot in sorted(lots, key=lambda l: -(l.value / max(l.weight, 1))):
        if used + lot.weight <= capacity:
            chosen.append(lot)
            used += lot.weight
    return chosen
