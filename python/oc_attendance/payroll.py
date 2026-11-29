"""Payroll checks — the payout formula shown on the Payout screen, re-computed
independently so a wrong figure is caught before salaries are paid.

    Per-Day  = Basic ÷ basis days   (calendar days, or working days — SOP 12.1)
    Gross    = Per-Day × Payable Days
    Net      = Gross + Overtime − Advance − Late Deduction
               (Staff: overtime is shown for reference only and not paid)

The backend remains the authority that produces the payout; this module only
re-computes and reports differences.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

TOLERANCE = 1.0   # rupees: the backend rounds gross to whole rupees


def _n(v, default=0.0) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return x if x == x else default   # NaN -> default


def overtime_paid(r: dict) -> float:
    if r.get("overtimeExcluded") or str(r.get("type", "")).lower() == "staff":
        return 0.0
    return _n(r.get("overtimeAmount"))


def per_day(r: dict, basis: str = "calendar_days") -> Optional[float]:
    days = _n(r.get("workingDays")) if basis == "working_days" else _n(r.get("totalDays"))
    return round(_n(r.get("basicSalary")) / days, 2) if days > 0 else None


def expected(r: dict) -> Dict[str, float]:
    pd = _n(r.get("perDay"))
    gross = pd * _n(r.get("payableDays"))
    net = gross + overtime_paid(r) - _n(r.get("advance")) - _n(r.get("lateDeduction"))
    return {"gross": gross, "net": net}


@dataclass
class Issue:
    code: str
    field: str
    expected: float
    actual: float
    note: str = ""

    def as_dict(self):
        return {"code": self.code, "field": self.field, "expected": round(self.expected, 2),
                "actual": round(self.actual, 2), "note": self.note}


def check_row(r: dict, basis: str = "calendar_days") -> List[Issue]:
    out: List[Issue] = []
    code = str(r.get("code") or r.get("email") or r.get("name") or "?")
    pd = per_day(r, basis)
    if pd is not None and abs(pd - _n(r.get("perDay"))) > TOLERANCE:
        out.append(Issue(code, "perDay", pd, _n(r.get("perDay")), "basic ÷ %s" % basis.replace("_", " ")))
    e = expected(r)
    if abs(e["gross"] - _n(r.get("gross"))) > TOLERANCE:
        out.append(Issue(code, "gross", e["gross"], _n(r.get("gross")), "per-day × payable days"))
    if abs(e["net"] - _n(r.get("net"))) > TOLERANCE:
        out.append(Issue(code, "net", e["net"], _n(r.get("net")), "gross + overtime − advance − late deduction"))
    payable = _n(r.get("payableDays"))
    total = _n(r.get("elapsedDays")) or _n(r.get("totalDays"))
    if total and payable > total + 1e-9:
        out.append(Issue(code, "payableDays", total, payable, "more payable days than days in the period"))
    if payable < 0 or _n(r.get("net")) < 0:
        out.append(Issue(code, "negative", 0, min(payable, _n(r.get("net"))), "negative payable days or net pay"))
    return out


def reconcile(rows: List[dict], basis: str = "calendar_days") -> Dict:
    issues = [i for r in rows for i in check_row(r, basis)]
    return {
        "employees": len(rows),
        "totalNet": round(sum(_n(r.get("net")) for r in rows), 2),
        "totalAdvance": round(sum(_n(r.get("advance")) for r in rows), 2),
        "totalLateDeduction": round(sum(_n(r.get("lateDeduction")) for r in rows), 2),
        "issues": [i.as_dict() for i in issues],
        "ok": not issues,
    }


# ---------------------------------------------------------------- in words
_ONE = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven",
        "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
_TEN = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _two(x: int) -> str:
    return _ONE[x] if x < 20 else _TEN[x // 10] + (" " + _ONE[x % 10] if x % 10 else "")


def _three(x: int) -> str:
    head = (_ONE[x // 100] + " Hundred" + (" " if x % 100 else "")) if x > 99 else ""
    return head + (_two(x % 100) if x % 100 else "")


def rupees_in_words(n) -> str:
    """Indian numbering (crore / lakh / thousand) — same as ``ocWords`` on the payslip."""
    n = int(abs(_n(n)) + 0.5)
    if not n:
        return "Zero"
    out = []
    cr, n = divmod(n, 10_000_000)
    la, n = divmod(n, 100_000)
    th, n = divmod(n, 1000)
    if cr:
        out.append(_three(cr) + " Crore")
    if la:
        out.append(_three(la) + " Lakh")
    if th:
        out.append(_three(th) + " Thousand")
    if n:
        out.append(_three(n))
    return " ".join(out)
