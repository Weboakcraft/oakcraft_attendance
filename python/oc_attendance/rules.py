"""Attendance rules for one day of one person.

The live backend decides ``status`` and ``late`` when it writes a row; these
functions re-derive the numbers around them (minutes late, early departure,
hours, overtime) so the nightly audit and the reports can use them.

Shift length and the full-day mark are settings (``Policy``), not constants
buried in code, so HR can change them without touching the logic.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .timeparse import minutes

PRESENT = ("Present", "Working")
OFF = ("Week Off", "Holiday", "Festival Holiday")


@dataclass(frozen=True)
class Policy:
    full_day_hours: float = 8.0        # the "full day" mark used by the dashboard
    shift_hours: float = 9.0           # shift start -> expected punch-out (incl. lunch)
    late_grace_min: int = 0            # the backend's own flag is authoritative; this is for raw rows
    early_grace_min: int = 0
    half_day_max_hours: float = 4.5    # used only to flag suspicious "Present" rows
    overtime_after_hours: float = 9.0
    arrival_buckets: tuple = field(default=(-10, 0, 15, 30))   # early / on time / late bands


DEFAULT = Policy()


def worked_hours(punch_in, punch_out) -> Optional[float]:
    """Hours between punches; handles a shift that crosses midnight."""
    a, b = minutes(punch_in), minutes(punch_out)
    if a is None or b is None:
        return None
    if b < a:
        b += 1440
    return round((b - a) / 60, 2)


def late_minutes(row: dict) -> int:
    """Minutes after the person's own shift start (0 when on time or unknown)."""
    a, s = minutes(row.get("punchIn")), minutes(row.get("timing"))
    if a is None or s is None:
        return 0
    return max(0, a - s)


def is_late(row: dict, policy: Policy = DEFAULT) -> bool:
    """Backend flag when present; otherwise the grace rule on the raw times."""
    if "late" in row and row["late"] not in (None, ""):
        return bool(row["late"]) and str(row["late"]).lower() not in ("false", "0", "no")
    return late_minutes(row) > policy.late_grace_min


def early_departure_minutes(row: dict, policy: Policy = DEFAULT) -> int:
    """How many minutes before the expected end of shift the person punched out."""
    s, o = minutes(row.get("timing")), minutes(row.get("punchOut"))
    if s is None or o is None or row.get("status") in OFF:
        return 0
    end = s + int(round(policy.shift_hours * 60))
    a = minutes(row.get("punchIn"))
    if a is not None and o < a:          # overnight
        o += 1440
    return max(0, (end - o) - policy.early_grace_min)


def overtime_hours(row: dict, policy: Policy = DEFAULT) -> float:
    h = row_hours(row)
    return round(max(0.0, h - policy.overtime_after_hours), 2)


def row_hours(row: dict) -> float:
    """The hours on the row, falling back to the punch times."""
    try:
        h = float(row.get("hours") or 0)
    except (TypeError, ValueError):
        h = 0.0
    if h:
        return h
    w = worked_hours(row.get("punchIn"), row.get("punchOut"))
    return w or 0.0


def arrival_bucket(row: dict, policy: Policy = DEFAULT) -> Optional[str]:
    """Same five bands as the dashboard's "Arrival pattern" chart."""
    a, s = minutes(row.get("punchIn")), minutes(row.get("timing"))
    if a is None or s is None:
        return None
    diff = a - s
    if is_late(row, policy):
        return "late_30_plus" if diff > 30 else "late_16_30" if diff > 15 else "late_1_15"
    return "early" if diff <= policy.arrival_buckets[0] else "on_time"
