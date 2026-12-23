"""Plain data containers shared by the matcher, the store and the CLI."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Surplus:
    """A flagged batch with units the clinic cannot use before expiry."""
    batch_id: int
    clinic_id: int
    drug_code: str
    surplus_qty: int
    hours_to_expiry: float
    unit_volume: int
    criticality: int
    max_transit_minutes: int
    cold_chain: bool = False
    priority: int = 3


@dataclass
class Deficit:
    """A clinic that is below its minimum level for a drug."""
    clinic_id: int
    drug_code: str
    deficit_qty: int
    daily_use: float
    shelf: list = field(default_factory=list)     # [(hours_to_expiry, consumable_units)] already on the shelf
    remaining: int = field(init=False)
    planned: int = field(init=False)              # units already promised to this clinic in this plan

    def __post_init__(self) -> None:
        self.remaining = self.deficit_qty
        self.planned = 0


@dataclass
class Lot:
    """One shipment: part (or all) of a batch going to one clinic."""
    batch_id: int
    drug_code: str
    src: int
    dst: int
    qty: int
    transit_minutes: int
    path: list[int]
    hours_to_expiry: float
    unit_volume: int
    criticality: int
    max_transit_minutes: int
    depart_offset_min: int = 0
    daily_use: float = 0.0          # receiving clinic's consumption rate
    ahead_units: int = 0            # stock the clinic consumes before this lot (FEFO)

    @property
    def weight(self) -> int:           # cold-box volume
        return self.qty * self.unit_volume

    @property
    def value(self) -> int:            # clinical value of rescuing it
        return self.qty * self.criticality

    @property
    def slack_hours(self) -> float:
        return self.hours_to_expiry - (self.depart_offset_min + self.transit_minutes) / 60


@dataclass
class Trip:
    src: int
    number: int
    start_offset_min: int
    lots: list[Lot]
    capacity: int

    @property
    def used(self) -> int:
        return sum(l.weight for l in self.lots)

    @property
    def value(self) -> int:
        return sum(l.value for l in self.lots)

    @property
    def units(self) -> int:
        return sum(l.qty for l in self.lots)


@dataclass
class Unrescued:
    batch_id: int
    clinic_id: int
    drug_code: str
    qty: int
    reason: str


@dataclass
class RescuePlan:
    strategy: str
    van_capacity: int
    trips: list[Trip]
    unrescued: list[Unrescued]
    at_risk_units: int
    hash_stats: dict = field(default_factory=dict)

    @property
    def lots(self) -> list[Lot]:
        return [l for t in self.trips for l in t.lots]

    @property
    def rescued_units(self) -> int:
        return sum(t.units for t in self.trips)

    @property
    def rescued_value(self) -> int:
        return sum(t.value for t in self.trips)

    @property
    def rescue_rate(self) -> float:
        return self.rescued_units / self.at_risk_units if self.at_risk_units else 1.0
