"""`export-graph`: writes one self-contained HTML file (inline SVG, no CDN, works offline)."""
from __future__ import annotations

import json
from pathlib import Path

from db.setup import get_dsn
from engine import store
from engine.matcher import build_plan

ROOT = Path(__file__).resolve().parent.parent


def build_payload(conn, *, with_plan: bool = True, capacity: int = 60, trips: int = 2,
                  strategy: str = "knapsack_edf") -> dict:
    clinics = conn.execute("SELECT clinic_id AS id, name, kind, map_x AS x, map_y AS y FROM clinics ORDER BY 1").fetchall()
    for c in clinics:
        c["x"], c["y"] = float(c["x"]), float(c["y"])

    pairs: dict[tuple[int, int], dict] = {}
    for r in conn.execute("SELECT from_clinic, to_clinic, transit_minutes FROM road_edges"):
        a, b = sorted((r["from_clinic"], r["to_clinic"]))
        e = pairs.setdefault((a, b), {"a": a, "b": b, "ab": None, "ba": None})
        e["ab" if r["from_clinic"] == a else "ba"] = r["transit_minutes"]

    risk = {c["id"]: {"units": 0, "min_hours": None, "batches": []} for c in clinics}
    for s in store.load_surpluses(conn):
        r = risk[s.clinic_id]
        r["units"] += s.surplus_qty
        r["min_hours"] = s.hours_to_expiry if r["min_hours"] is None else min(r["min_hours"], s.hours_to_expiry)
        r["batches"].append({"drug": s.drug_code, "units": s.surplus_qty, "hours": round(s.hours_to_expiry, 1)})
    short = {c["id"]: [] for c in clinics}
    for d in store.load_deficits(conn):
        short[d.clinic_id].append({"drug": d.drug_code, "units": d.deficit_qty})

    plan_data, summary = [], None
    if with_plan:
        plan = build_plan(store.load_surpluses(conn), store.load_deficits(conn), store.load_graph(conn),
                          van_capacity=capacity, trips_per_source=trips, strategy=strategy)
        for t in plan.trips:
            for l in t.lots:
                plan_data.append({"src": l.src, "dst": l.dst, "drug": l.drug_code, "qty": l.qty,
                                  "minutes": l.transit_minutes, "limit": l.max_transit_minutes,
                                  "path": l.path, "trip": t.number, "slackDays": round(l.slack_hours / 24, 1)})
        summary = {"atRisk": plan.at_risk_units, "rescued": plan.rescued_units,
                   "strategy": plan.strategy, "capacity": plan.van_capacity,
                   "unrescued": [{"clinic": u.clinic_id, "drug": u.drug_code, "qty": u.qty, "reason": u.reason}
                                 for u in plan.unrescued]}
    now = store.sim_now(conn)
    return {"clock": now.strftime("%a %d %b %Y, %H:%M"), "clinics": clinics, "roads": list(pairs.values()),
            "risk": risk, "short": short, "lots": plan_data, "summary": summary}


def export(out: str = "out/graph.html", **kw) -> Path:
    conn = store.connect(get_dsn())
    payload = build_payload(conn, **kw)
    conn.close()
    html = (ROOT / "templates" / "graph.html").read_text()
    data = json.dumps(payload).replace("</", "<\\/")
    target = (ROOT / out) if not Path(out).is_absolute() else Path(out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html.replace("/*__DATA__*/null", data))
    return target
