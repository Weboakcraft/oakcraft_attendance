"""Time and date parsing — a faithful port of ``ocParseHM`` in index.html.

Values from Google Sheets / Apps Script arrive in many shapes: ``"09:30"``,
``"09:30:00"``, ``"9:30 AM"``, an ISO date-time, a legacy spreadsheet string
such as ``"Sat Dec 30 1899 09:30:00 GMT+0530"``, a day fraction (0.395833) or
decimal hours (9.5). Everything is normalised to ``(hour, minute)``.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Optional, Tuple

HM = Tuple[int, int]

# The office runs on India time; ISO values carrying an offset are converted to it.
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

_PLAIN = re.compile(r"^(\d{1,2}):(\d{2})(?::\d{2})?\s*([AaPp][Mm])?$")
_LEGACY = re.compile(r"^[A-Za-z]{3}\s+[A-Za-z]{3}\s+\d{1,2}\s+\d{4}\s+(\d{1,2}):(\d{2})")
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}[T\s]\d{1,2}:\d{2}")
_ANY = re.compile(r"(\d{1,2}):(\d{2})")


def parse_hm(v, tz: dt.tzinfo = IST) -> Optional[HM]:
    """Return ``(hour, minute)`` or ``None`` if the value holds no clock time."""
    if v is None or v == "":
        return None
    if isinstance(v, dt.datetime):
        if v.tzinfo is not None:
            v = v.astimezone(tz)
        return (v.hour, v.minute)
    if isinstance(v, dt.time):
        return (v.hour, v.minute)
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        if 0 < v < 1:                                   # day fraction: 0.395833 = 09:30
            tm = round(v * 1440)
            return ((tm // 60) % 24, tm % 60)
        if 1 <= v <= 24:                                # decimal hours: 9.5 = 09:30
            wh = int(v)
            return (wh % 24, round((v - wh) * 60) % 60)
        try:                                            # epoch milliseconds
            d = dt.datetime.fromtimestamp(v / 1000, tz)
            return (d.hour, d.minute)
        except (OverflowError, OSError, ValueError):
            return None
    s = str(v).strip()
    if not s:
        return None
    m = _PLAIN.match(s)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
        if m.group(3):
            pm = m.group(3)[0] in "Pp"
            if pm and h < 12:
                h += 12
            if not pm and h == 12:
                h = 0
        if h <= 23 and mi <= 59:
            return (h % 24, mi)
    m = _LEGACY.match(s)
    if m:                                               # keep the literal clock time
        return (int(m.group(1)) % 24, int(m.group(2)))
    if _ISO.match(s):
        try:
            d = dt.datetime.fromisoformat(s.replace("Z", "+00:00").replace(" ", "T", 1))
        except ValueError:
            d = None
        if d is not None:
            if d.tzinfo is not None:
                if d.year < 1970:
                    # Time-only cells sit on 1899/1900 where historic offsets are
                    # unreliable: apply today's offset instead (as the app does).
                    mins = d.astimezone(dt.timezone.utc)
                    off = tz.utcoffset(dt.datetime.now()) or dt.timedelta()
                    tot = (mins.hour * 60 + mins.minute + int(off.total_seconds() // 60)) % 1440
                    return (tot // 60, tot % 60)
                d = d.astimezone(tz)
            return (d.hour, d.minute)
    m = _ANY.search(s)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
        if re.search(r"[Pp][Mm]", s) and h < 12:
            h += 12
        if re.search(r"[Aa][Mm]", s) and h == 12:
            h = 0
        if h <= 23 and mi <= 59:
            return (h, mi)
    return None


def minutes(v) -> Optional[int]:
    """Minutes after midnight, or ``None``."""
    hm = parse_hm(v)
    return hm[0] * 60 + hm[1] if hm else None


def fmt_12h(v) -> str:
    """``"9:30 AM"`` — the format used across the app and its exports."""
    hm = parse_hm(v)
    if not hm:
        return ""
    h, m = hm
    return "%d:%02d %s" % ((h + 11) % 12 + 1, m, "PM" if h >= 12 else "AM")


def day(v) -> str:
    """The ``YYYY-MM-DD`` part of a date value."""
    if isinstance(v, dt.datetime):
        return v.date().isoformat()
    if isinstance(v, dt.date):
        return v.isoformat()
    return str(v or "")[:10]


def date_range(start: str, end: str, limit: int = 62):
    """Every date from ``start`` to ``end`` inclusive (same 62-day cap as the app)."""
    d = dt.date.fromisoformat(start)
    e = dt.date.fromisoformat(end)
    out = []
    while d <= e and len(out) < limit:
        out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out
