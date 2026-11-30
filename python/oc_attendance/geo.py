"""The office geofence — identical rules to js/geo.js and the Apps Script patch.

A punch is valid only when the reading is
  * within the office radius, which can never exceed 100 m, and
  * accurate enough to prove it: ±50 m or better, or so close to the office
    that the whole error circle is inside the radius (distance + error ≤ radius).
Used by the nightly audit to flag any row that slipped past these rules.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

MAX_RADIUS_M = 100
MAX_ACC_M = 50
FIX_MAX_AGE_S = 30


def haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r, rad = 6371000.0, math.pi / 180
    dla, dlo = (lat2 - lat1) * rad, (lng2 - lng1) * rad
    a = math.sin(dla / 2) ** 2 + math.cos(lat1 * rad) * math.cos(lat2 * rad) * math.sin(dlo / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


@dataclass(frozen=True)
class GeoResult:
    ok: bool
    reason: str                 # '' | 'acc' | 'far' | 'nofix' | 'none'
    dist: Optional[float] = None
    radius: int = MAX_RADIUS_M


def effective_radius(setting) -> int:
    try:
        v = float(setting or 0)
    except (TypeError, ValueError):
        v = 0
    return int(min(v, MAX_RADIUS_M)) if v > 0 else MAX_RADIUS_M


def evaluate(lat, lng, accuracy, office: Optional[dict]) -> GeoResult:
    if not (office and office.get("lat") and office.get("lng")):
        return GeoResult(True, "none")
    radius = effective_radius(office.get("radius"))
    try:
        lat, lng, acc = float(lat), float(lng), float(accuracy)
    except (TypeError, ValueError):
        return GeoResult(False, "nofix", None, radius)
    if not all(map(math.isfinite, (lat, lng, acc))):
        return GeoResult(False, "nofix", None, radius)
    dist = haversine_m(lat, lng, float(office["lat"]), float(office["lng"]))
    precise = acc <= MAX_ACC_M
    certain = dist + acc <= radius          # the whole error circle is inside the zone
    if dist > radius:
        return GeoResult(False, "far" if precise else "acc", dist, radius)
    if not (precise or certain):
        return GeoResult(False, "acc", dist, radius)
    return GeoResult(True, "", dist, radius)
