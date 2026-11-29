"""Data-quality checks on attendance rows.

Each finding names the employee code and date only — never photos, phone
numbers or locations — so the result is safe to write to an audit sheet.
"""
from __future__ import annotations

import datetime as dt
from collections import Counter
from typing import Dict, List, Optional

from . import geo, rules
from .timeparse import day, parse_hm

STATUSES = {"Present", "Working", "Half Day", "Absent", "Paid Leave", "Week Off", "Holiday", "Festival Holiday"}


def _f(code, date, kind, detail=""):
    return {"code": code, "date": date, "kind": kind, "detail": detail}


def check_rows(rows: List[dict], today: Optional[str] = None, office: Optional[dict] = None,
               policy: rules.Policy = rules.DEFAULT) -> List[dict]:
    today = today or dt.date.today().isoformat()
    out: List[dict] = []
    seen = Counter((day(r.get("date")), str(r.get("code") or r.get("email") or r.get("name"))) for r in rows)
    for (d, code), n in seen.items():
        if n > 1:
            out.append(_f(code, d, "duplicate_day", "%d rows for the same person and day" % n))
    for r in rows:
        d = day(r.get("date"))
        code = str(r.get("code") or r.get("email") or r.get("name") or "?")
        st = r.get("status")
        pin, pout = r.get("punchIn"), r.get("punchOut")
        try:
            dt.date.fromisoformat(d)
        except ValueError:
            out.append(_f(code, d, "bad_date"))
            continue
        if d > today:
            out.append(_f(code, d, "future_date"))
        if st and st not in STATUSES:
            out.append(_f(code, d, "unknown_status", str(st)))
        if pin and parse_hm(pin) is None:
            out.append(_f(code, d, "unreadable_punch_in", str(pin)[:20]))
        if pout and parse_hm(pout) is None:
            out.append(_f(code, d, "unreadable_punch_out", str(pout)[:20]))
        if pin and not pout and d < today and st not in ("Absent", "Paid Leave", "Week Off", "Holiday", "Festival Holiday"):
            out.append(_f(code, d, "missing_punch_out"))
        if pout and not pin:
            out.append(_f(code, d, "punch_out_without_in"))
        if st in ("Present", "Working", "Half Day") and not pin:
            out.append(_f(code, d, "present_without_punch"))
        if st == "Absent" and pin:
            out.append(_f(code, d, "absent_with_punch"))
        w = rules.worked_hours(pin, pout)
        if w is not None:
            if w > 16:
                out.append(_f(code, d, "implausible_hours", "%.1f h" % w))
            try:
                h = float(r.get("hours") or 0)
            except (TypeError, ValueError):
                h = 0
            if h and abs(h - w) > 0.25:
                out.append(_f(code, d, "hours_mismatch", "row %.2f h vs punches %.2f h" % (h, w)))
            if st == "Present" and w < policy.half_day_max_hours:
                out.append(_f(code, d, "short_present_day", "%.1f h marked Present" % w))
        if office and r.get("latIn") not in (None, "") and r.get("lngIn") not in (None, ""):
            g = geo.evaluate(r.get("latIn"), r.get("lngIn"), r.get("accIn", 0), office)
            if not g.ok and g.reason in ("far", "acc"):
                out.append(_f(code, d, "outside_geofence" if g.reason == "far" else "poor_gps",
                              "%dm" % round(g.dist or 0)))
    return out


def summarise(findings: List[dict]) -> Dict[str, int]:
    return dict(Counter(f["kind"] for f in findings))


def duplicate_client_ids(punches: List[dict]) -> List[str]:
    """clientIds that were written more than once (should always be empty)."""
    c = Counter(p.get("clientId") for p in punches if p.get("clientId"))
    return sorted(k for k, n in c.items() if n > 1)

