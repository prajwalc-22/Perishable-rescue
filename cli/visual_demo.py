"""`visual-demo`: one self-contained HTML story player (inline SVG, no CDN, works offline).

It really runs the scenario twice against the database (no rescue vs a rescue pass every
morning) and records what happened day by day, so every number on screen comes from the engine.
"""
from __future__ import annotations

import json
import webbrowser
from pathlib import Path

from db.setup import get_dsn, reseed
from engine import store

from .simulate import rescue_pass

ROOT = Path(__file__).resolve().parent.parent


def _frames(dsn: str, *, rescue: bool, days: int, capacity: int, trips: int, strategy: str):
    reseed(dsn)
    conn = store.connect(dsn)
    start = store.sim_now(conn)
    frames, short0 = [], {}
    for day in range(days + 1):
        if day:
            store.advance_clock(conn, 1)
        risk: dict[int, int] = {}
        for s in store.load_surpluses(conn):
            risk[s.clinic_id] = risk.get(s.clinic_id, 0) + s.surplus_qty
        if day == 0:
            for d in store.load_deficits(conn):
                short0[d.clinic_id] = short0.get(d.clinic_id, 0) + d.deficit_qty
        lots = []
        if rescue:
            _, results = rescue_pass(dsn, conn, strategy=strategy, capacity=capacity, trips=trips)
            for r in results:
                if r.ok:
                    lots.append({"src": r.lot.src, "dst": r.lot.dst, "drug": r.lot.drug_code, "qty": r.lot.qty,
                                 "minutes": r.lot.transit_minutes, "path": r.lot.path})
        conn.commit()
        wasted = {row["from_clinic"]: int(row["q"]) for row in conn.execute(
            """SELECT from_clinic, SUM(quantity) AS q FROM transfer_logs
                WHERE action = 'wasted' AND sim_time > %s GROUP BY 1""", (start,))}
        rescued = int(conn.execute("SELECT COALESCE(SUM(quantity), 0) AS q FROM transfer_logs "
                                   "WHERE action = 'dispatched'").fetchone()["q"])
        conn.commit()
        frames.append({"day": day, "clock": store.sim_now(conn).strftime("%a %d %b"), "risk": risk,
                       "lots": lots, "wasted": wasted, "wastedTotal": sum(wasted.values()),
                       "rescuedTotal": rescued})
        conn.commit()
    conn.close()
    return frames, short0


def build_payload(dsn: str, *, days: int = 14, capacity: int = 60, trips: int = 2,
                  strategy: str = "knapsack_edf") -> dict:
    kw = dict(days=days, capacity=capacity, trips=trips, strategy=strategy)
    off, _ = _frames(dsn, rescue=False, **kw)
    on, short0 = _frames(dsn, rescue=True, **kw)
    conn = store.connect(dsn)
    clinics = conn.execute("SELECT clinic_id AS id, name, kind, map_x AS x, map_y AS y FROM clinics ORDER BY 1").fetchall()
    for c in clinics:
        c["x"], c["y"] = float(c["x"]), float(c["y"])
    roads = sorted({tuple(sorted((r["from_clinic"], r["to_clinic"])))
                    for r in conn.execute("SELECT from_clinic, to_clinic FROM road_edges")})
    conn.close()
    reseed(dsn)                                       # leave the database at day 0, ready for the next demo
    return {"days": days, "clinics": clinics, "roads": [{"a": a, "b": b} for a, b in roads],
            "off": off, "on": on, "short0": short0}


def export(out: str = "out/visual_demo.html", **kw) -> Path:
    payload = build_payload(get_dsn(), **kw)
    html = (ROOT / "templates" / "visual_demo.html").read_text(encoding="utf-8")
    data = json.dumps(payload).replace("</", "<\\/")
    target = (ROOT / out) if not Path(out).is_absolute() else Path(out)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html.replace("/*__DATA__*/null", data), encoding="utf-8")
    return target


def open_in_browser(path: Path) -> None:
    webbrowser.open(path.resolve().as_uri())
