"""Exports: attendance register, monthly summary and payout — CSV (always) and
Excel (when ``openpyxl`` is installed).

Every text cell is protected against spreadsheet formula injection the same
way the app's own CSV export is: a value starting with = + - @ or a tab is
prefixed with an apostrophe, so ``=HYPERLINK(...)`` in a name is shown as
text, never run.
"""
from __future__ import annotations

import csv
import io
from typing import Iterable, List, Sequence

from . import analytics, rules
from .timeparse import day, fmt_12h

_DANGER = ("=", "+", "-", "@", "\t", "\r")


def safe_cell(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return v
    s = "" if v is None else str(v)
    if s and s[0] in _DANGER:
        # a plain negative number is data, not a formula
        try:
            float(s)
            return s
        except ValueError:
            return "'" + s
    return s


def to_csv(header: Sequence[str], rows: Iterable[Sequence]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n")
    w.writerow(header)
    for r in rows:
        w.writerow([safe_cell(c) for c in r])
    return "﻿" + buf.getvalue()    # BOM so Excel opens ₹ and Hindi names correctly


REGISTER_HEADER = ["Date", "Code", "Employee", "Shift", "Punch In", "Punch Out", "Hours", "Status",
                   "Late (min)", "Early out (min)", "Overtime (h)"]


def register_rows(rows: List[dict], policy: rules.Policy = rules.DEFAULT):
    for r in sorted(rows, key=lambda x: (day(x.get("date")), str(x.get("code") or ""))):
        yield [day(r.get("date")), r.get("code"), r.get("name"), fmt_12h(r.get("timing")),
               fmt_12h(r.get("punchIn")), fmt_12h(r.get("punchOut")), rules.row_hours(r) or "",
               r.get("status"), rules.late_minutes(r) if r.get("late") else 0,
               rules.early_departure_minutes(r, policy) if r.get("punchOut") else 0,
               rules.overtime_hours(r, policy)]


SUMMARY_HEADER = ["Code", "Employee", "Present", "Half day", "Absent", "Paid leave", "Late",
                  "Late (min)", "Early outs", "Attendance %", "On time %", "Avg in", "Hours",
                  "Avg h/day", "Overtime (h)", "Missing punch-out"]


def summary_rows(people: List[dict]):
    for p in sorted(people, key=lambda x: str(x.get("code") or "")):
        avg_in = p.get("avgIn")
        yield [p.get("code"), p.get("name"), p["present"], p["half"], p["absent"], p["leave"], p["late"],
               p["lateMin"], p["earlyOut"], p["rate"], p["punct"],
               ("%02d:%02d" % divmod(avg_in, 60)) if avg_in is not None else "", p["hours"], p["avgH"],
               p["overtime"], p["missingOut"]]


PAYOUT_HEADER = ["Code", "Employee", "Payable days", "Basic", "Per day", "Gross", "Overtime", "Advance",
                 "Late deduction", "Net payable"]


def payout_rows(rows: List[dict]):
    for r in rows:
        yield [r.get("code"), r.get("name"), r.get("payableDays"), r.get("basicSalary"), r.get("perDay"),
               r.get("gross"), r.get("overtimeAmount"), r.get("advance"), r.get("lateDeduction"), r.get("net")]


def month_summary(rows: List[dict], policy: rules.Policy = rules.DEFAULT) -> str:
    people = analytics.person_stats(rows, policy)
    return to_csv(SUMMARY_HEADER, summary_rows(people))


def write_xlsx(path: str, sheets: dict) -> bool:
    """``sheets`` = {"Sheet name": (header, rows)}. Returns False without openpyxl."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
    except ImportError:
        return False
    wb = Workbook()
    wb.remove(wb.active)
    head_fill = PatternFill("solid", fgColor="1D4ED8")
    for name, (header, rows) in sheets.items():
        ws = wb.create_sheet(name[:31])
        ws.append(list(header))
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = head_fill
            c.alignment = Alignment(vertical="center")
        for r in rows:
            ws.append([safe_cell(v) for v in r])
        ws.freeze_panes = "A2"
        for i, col in enumerate(ws.columns, 1):
            width = max(len(str(c.value or "")) for c in col)
            ws.column_dimensions[col[0].column_letter].width = min(42, max(9, width + 2))
    wb.save(path)
    return True
