"""Attendance statistics — a line-for-line port of ``dbStats`` in index.html,
so the nightly report and the on-screen dashboard always agree.

Extra figures the dashboard does not show (minutes late, early departures,
overtime) are added on top; the shared figures are computed identically and
the parity test (tests/python/test_parity_js.py) runs both and compares.
"""
from __future__ import annotations

from collections import OrderedDict
from typing import Dict, Iterable, List

from . import rules
from .timeparse import day, minutes

FULL_DAY = 8  # DB_FULLDAY in index.html


def pct(n: float, d: float) -> float:
    """``dbPct``: one decimal place, 0 when there is nothing to divide by."""
    if d <= 0:
        return 0
    return _js_round(n / d * 1000) / 10


def _js_round(x: float) -> int:
    """JavaScript ``Math.round`` (halves go up, also for negatives)."""
    import math
    return int(math.floor(x + 0.5))


def _key(r: dict) -> str:
    return r.get("email") or r.get("code") or r.get("name") or ""


def person_stats(rows: Iterable[dict], policy: rules.Policy = rules.DEFAULT) -> List[dict]:
    by: "OrderedDict[str, dict]" = OrderedDict()
    for r in rows:
        k = _key(r)
        p = by.get(k)
        if p is None:
            p = by[k] = {"name": r.get("name"), "code": r.get("code"), "email": r.get("email"),
                         "present": 0, "half": 0, "absent": 0, "leave": 0, "off": 0, "late": 0,
                         "lateMin": 0, "hours": 0.0, "extra": 0.0, "inMins": [], "days": {},
                         # additions (not on the dashboard)
                         "earlyOut": 0, "earlyMin": 0, "overtime": 0.0, "missingOut": 0}
        p["days"][day(r.get("date"))] = r
        st = r.get("status")
        if st in ("Present", "Working"):
            p["present"] += 1
        elif st == "Half Day":
            p["half"] += 1
        elif st == "Absent":
            p["absent"] += 1
        elif st == "Paid Leave":
            p["leave"] += 1
        else:
            p["off"] += 1
        if r.get("late"):
            p["late"] += 1
            a, s = minutes(r.get("punchIn")), minutes(r.get("timing"))
            if a is not None and s is not None and a > s:
                p["lateMin"] += a - s
        try:
            h = float(r.get("hours") or 0)
        except (TypeError, ValueError):
            h = 0.0
        p["hours"] += h
        if h > FULL_DAY:
            p["extra"] += h - FULL_DAY
        m = minutes(r.get("punchIn"))
        if m is not None:
            p["inMins"].append(m)
        e = rules.early_departure_minutes(r, policy)
        if e > 0 and r.get("punchOut"):
            p["earlyOut"] += 1
            p["earlyMin"] += e
        p["overtime"] += rules.overtime_hours(r, policy)
        if r.get("punchIn") and not r.get("punchOut") and st not in ("Working",):
            p["missingOut"] += 1
    out = []
    for p in by.values():
        work = p["present"] + p["half"] + p["absent"]
        p["rate"] = pct(p["present"] + p["half"] * 0.5, work)
        p["attended"] = p["present"] + p["half"]
        p["punct"] = pct(p["attended"] - p["late"], p["attended"]) if p["attended"] else 0
        p["avgIn"] = _js_round(sum(p["inMins"]) / len(p["inMins"])) if p["inMins"] else None
        p["avgH"] = _js_round(p["hours"] / p["attended"] * 10) / 10 if p["attended"] else 0
        p["hours"] = _js_round(p["hours"] * 10) / 10
        p["extra"] = _js_round(p["extra"] * 10) / 10
        p["overtime"] = round(p["overtime"], 2)
        out.append(p)
    return out


def daily_stats(rows: List[dict], dates: List[str]) -> List[dict]:
    out = []
    for ds in dates:
        o = {"date": ds, "present": 0, "half": 0, "absent": 0, "leave": 0, "late": 0}
        for r in rows:
            if day(r.get("date")) != ds:
                continue
            st = r.get("status")
            if st in ("Present", "Working"):
                o["present"] += 1
            elif st == "Half Day":
                o["half"] += 1
            elif st == "Absent":
                o["absent"] += 1
            elif st == "Paid Leave":
                o["leave"] += 1
            if r.get("late"):
                o["late"] += 1
        o["exp"] = o["present"] + o["half"] + o["absent"] + o["leave"]
        o["rate"] = pct(o["present"] + o["half"], o["exp"]) if o["exp"] else None
        out.append(o)
    return out


def stats(rows: List[dict], dates: List[str], policy: rules.Policy = rules.DEFAULT) -> Dict:
    """``dbStats(rows, dates)`` → ``{people, daily, tot}``."""
    people = person_stats(rows, policy)
    daily = daily_stats(rows, dates)
    tot = {"present": 0, "half": 0, "absent": 0, "leave": 0, "late": 0, "hours": 0.0, "extra": 0.0}
    for p in people:
        for k in tot:
            tot[k] += p[k]
    tot["rate"] = pct(tot["present"] + tot["half"] * 0.5, tot["present"] + tot["half"] + tot["absent"])
    tot["punct"] = pct(tot["present"] + tot["half"] - tot["late"], tot["present"] + tot["half"])
    return {"people": people, "daily": daily, "tot": tot}


def arrivals(rows: Iterable[dict], policy: rules.Policy = rules.DEFAULT) -> Dict[str, int]:
    """Counts for the five arrival bands (``dbArrivals``)."""
    out = {"early": 0, "on_time": 0, "late_1_15": 0, "late_16_30": 0, "late_30_plus": 0}
    for r in rows:
        b = rules.arrival_bucket(r, policy)
        if b:
            out[b] += 1
    return out
