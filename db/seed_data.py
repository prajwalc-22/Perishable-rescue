"""Deterministic synthetic dataset (pure Python, no database needed).

15 clinics, 24 road links (48 directed edges), 10 drugs, ~110 batches.
A handful of hand-placed 'story' batches create realistic rescue situations,
including stock that genuinely cannot be saved (so rescue rates are honest).
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

CLOCK_START = datetime(2026, 3, 2, 8, 0, tzinfo=timezone.utc)

# (id, name, kind, map_x, map_y)
CLINICS = [
    (1, "Central City Hospital", "hospital", 50, 48),
    (2, "North District Hospital", "hospital", 50, 10),
    (3, "South District Hospital", "hospital", 52, 90),
    (4, "Eastside PHC", "phc", 80, 46),
    (5, "Westside PHC", "phc", 16, 48),
    (6, "Lakeview PHC", "phc", 70, 22),
    (7, "Hillcrest PHC", "phc", 90, 10),
    (8, "Riverside PHC", "phc", 14, 88),
    (9, "Parkside PHC", "phc", 62, 58),
    (10, "MedPoint Pharmacy A", "pharmacy", 30, 24),
    (11, "MedPoint Pharmacy B", "pharmacy", 34, 80),
    (12, "CareFirst Pharmacy", "pharmacy", 76, 66),
    (13, "HealthPlus Pharmacy", "pharmacy", 22, 68),
    (14, "Greenfield Pharmacy", "pharmacy", 92, 78),
    (15, "Unity Pharmacy", "pharmacy", 72, 88),
]

# (code, name, category, cold_chain, max_transit_min, unit_volume, criticality, shelf_life_days)
DRUGS = [
    ("INS-R", "Insulin Regular 10 mL vial", "endocrine", True, 60, 1, 9, 365),
    ("INS-G", "Insulin Glargine pen", "endocrine", True, 60, 2, 9, 365),
    ("VAC-HB", "Hepatitis B vaccine", "vaccine", True, 45, 2, 6, 540),
    ("AB-CEF", "Ceftriaxone 1 g injection", "antibiotic", False, 240, 1, 8, 730),
    ("AB-AMX", "Amoxicillin 500 mg bottle", "antibiotic", False, 480, 3, 5, 730),
    ("EM-ADR", "Adrenaline 1 mg ampoule", "emergency", False, 240, 1, 10, 540),
    ("EM-ATR", "Atropine injection", "emergency", False, 240, 1, 8, 540),
    ("AN-DIC", "Diclofenac injection", "analgesic", False, 480, 1, 3, 730),
    ("ON-HEP", "Heparin 5000 IU vial", "anticoagulant", False, 360, 2, 7, 730),
    ("AS-SAL", "Salbutamol respules", "respiratory", False, 480, 3, 4, 730),
]

# Undirected road links (a, b, base minutes). Reverse direction gets +-traffic noise.
ROAD_LINKS = [
    (1, 2, 18), (1, 3, 20), (1, 4, 12), (1, 5, 14), (1, 9, 9),
    (2, 10, 10), (2, 6, 15), (2, 7, 22), (6, 7, 12), (6, 4, 13),
    (5, 10, 17), (5, 13, 19), (4, 9, 8), (4, 12, 14), (9, 12, 10),
    (12, 14, 12), (12, 15, 15), (14, 15, 12), (3, 11, 13), (3, 15, 18),
    (11, 8, 9), (11, 13, 11), (13, 8, 16), (14, 7, 40),
]

BASE_DAILY_USE = {
    "hospital": {"INS-R": 8, "INS-G": 6, "VAC-HB": 4, "AB-CEF": 15, "AB-AMX": 10,
                 "EM-ADR": 6, "EM-ATR": 4, "AN-DIC": 12, "ON-HEP": 6, "AS-SAL": 8},
    "phc": {"INS-R": 4, "INS-G": 3, "VAC-HB": 3, "AB-CEF": 5, "AB-AMX": 6,
            "EM-ADR": 3, "EM-ATR": 2, "AN-DIC": 4, "ON-HEP": 2, "AS-SAL": 4},
    "pharmacy": {"INS-R": 5, "INS-G": 4, "AB-CEF": 3, "AB-AMX": 8, "AN-DIC": 3, "AS-SAL": 5},
}

# (clinic, drug) -> share of the minimum level currently on the shelf (low = short of stock)
SHORTAGES = {
    (4, "INS-R"): 0.15, (5, "INS-R"): 0.20, (9, "INS-R"): 0.25, (12, "INS-R"): 0.20, (13, "INS-R"): 0.25,
    (4, "EM-ADR"): 0.20, (5, "EM-ADR"): 0.25, (9, "EM-ADR"): 0.20, (6, "EM-ADR"): 0.20,
    (6, "AB-CEF"): 0.20, (7, "AB-CEF"): 0.25, (4, "AB-CEF"): 0.30, (10, "AB-CEF"): 0.25,
    (5, "VAC-HB"): 0.20, (8, "VAC-HB"): 0.20,
    (11, "INS-G"): 0.20, (15, "INS-G"): 0.20, (12, "INS-G"): 0.25, (13, "INS-G"): 0.20,
    (14, "INS-G"): 0.25, (5, "INS-G"): 0.25,
    (4, "AS-SAL"): 0.25, (5, "AS-SAL"): 0.20, (9, "AS-SAL"): 0.25, (6, "AS-SAL"): 0.25,
    (4, "AB-AMX"): 0.20, (5, "AB-AMX"): 0.20, (9, "AB-AMX"): 0.25, (13, "AB-AMX"): 0.25,
    (6, "ON-HEP"): 0.20, (7, "ON-HEP"): 0.20, (3, "ON-HEP"): 0.30,
    (6, "EM-ATR"): 0.25, (7, "EM-ATR"): 0.25, (9, "EM-ATR"): 0.25, (3, "AB-CEF"): 0.35,
}

# Hand-placed near-expiry stock: (label, clinic, drug, quantity, days until expiry from clock start)
STORY_BATCHES = [
    ("S1", 1, "INS-R", 70, 3),    # hospital overstock of insulin
    ("S2", 1, "EM-ADR", 30, 2),   # emergency adrenaline, tight deadline
    ("S3", 2, "AB-CEF", 90, 4),
    ("S4", 3, "VAC-HB", 40, 3),   # cold chain, 45 min limit
    ("S5", 3, "INS-G", 50, 5),
    ("S6", 10, "AS-SAL", 60, 6),
    ("S7", 12, "AB-AMX", 80, 5),  # bulky bottles: exceeds one van load
    ("S8", 2, "ON-HEP", 45, 3),
    ("U1", 7, "VAC-HB", 36, 3),   # remote clinic: no demand within the 45 min cold-chain limit
    ("U2", 14, "AN-DIC", 50, 4),  # nobody is short of diclofenac: cannot be rescued
    ("E2", 13, "EM-ADR", 12, 1),  # pharmacy batch with no usage policy
    ("W1", 1, "INS-G", 90, 9),    # wave 2: enters the 7-day window later
    ("W2", 3, "AB-CEF", 160, 10),
    ("W3", 2, "EM-ATR", 40, 8),
    ("X1", 8, "AB-AMX", 25, -2),  # already expired when the demo starts
]


def build_dataset() -> dict:
    rng = random.Random(7)
    drugs = {d[0]: d for d in DRUGS}
    kinds = {c[0]: c[2] for c in CLINICS}

    edges = []
    for a, b, minutes in ROAD_LINKS:
        edges.append((a, b, minutes))
        edges.append((b, a, max(1, round(minutes * rng.uniform(0.9, 1.25)))))

    policies, batches = [], []
    for clinic_id, _, kind, _, _ in CLINICS:
        for drug_code, base in BASE_DAILY_USE[kind].items():
            rate = max(1, round(base * rng.uniform(0.9, 1.15)))
            min_level = rate * 7
            policies.append((clinic_id, drug_code, min_level, rate))
            share = SHORTAGES.get((clinic_id, drug_code))
            qty = round(min_level * share) if share is not None else round(min_level * rng.uniform(1.5, 2.8))
            days = rng.randint(90, 300)
            shelf = drugs[drug_code][7]
            expires = CLOCK_START + timedelta(days=days)
            batches.append((clinic_id, drug_code, f"B{clinic_id:02d}-{drug_code}-A", max(qty, 1),
                            expires - timedelta(days=shelf), expires))

    for label, clinic_id, drug_code, qty, days in STORY_BATCHES:
        expires = CLOCK_START + timedelta(days=days)
        shelf = drugs[drug_code][7]
        batches.append((clinic_id, drug_code, f"{label}-{drug_code}", qty,
                        expires - timedelta(days=shelf), expires))

    return {"clinics": CLINICS, "drugs": DRUGS, "edges": edges,
            "policies": policies, "batches": batches, "kinds": kinds}


def road_edges() -> list[tuple[int, int, int]]:
    """Directed (from, to, minutes) edges, usable without a database."""
    return build_dataset()["edges"]
