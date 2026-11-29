"""Command line.

    python -m oc_attendance check   --input month.json          # validate a local export
    python -m oc_attendance report  --input month.json --out out/ [--xlsx]
    python -m oc_attendance nightly [--month 2026-11]           # GitHub Actions job

``month.json`` is the same shape ``pyExport`` returns:
    {"rows": [...attendance rows...], "payout": {"rows": [...], "basis": "..."},
     "geofence": {"lat":..,"lng":..,"radius":..}}

Logs print counts only — no names, photos, phone numbers or locations — because
GitHub Actions logs of a public repository are public.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from typing import Optional

from . import analytics, payroll, reports, validation
from .sheets import AppsScriptClient, SheetsError
from .timeparse import date_range


def _month_bounds(month: str):
    y, m = int(month[:4]), int(month[5:7])
    first = dt.date(y, m, 1)
    last = (dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1))
    return first.isoformat(), last.isoformat()


def audit(data: dict, month: str, today: Optional[str] = None) -> dict:
    """The nightly audit: statistics, data checks and payout reconciliation."""
    today = today or dt.date.today().isoformat()
    rows = data.get("rows") or []
    first, last = _month_bounds(month)
    dates = date_range(first, min(last, today))
    st = analytics.stats(rows, dates)
    findings = validation.check_rows(rows, today=today, office=data.get("geofence"))
    pay = data.get("payout") or {}
    rec = payroll.reconcile(pay.get("rows") or [], pay.get("basis") or "calendar_days")
    dup = validation.duplicate_client_ids(data.get("punches") or [])
    return {
        "month": month,
        "generatedAt": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "rows": len(rows),
        "employees": len(st["people"]),
        "attendanceRate": st["tot"]["rate"],
        "punctuality": st["tot"]["punct"],
        "late": st["tot"]["late"],
        "absent": st["tot"]["absent"],
        "hours": round(st["tot"]["hours"], 1),
        "arrivals": analytics.arrivals(rows),
        "findings": findings,
        "findingCounts": validation.summarise(findings),
        "payroll": rec,
        "duplicateClientIds": dup,
        "ok": rec["ok"] and not dup and not any(f["kind"] in ("duplicate_day", "outside_geofence") for f in findings),
    }


def _print_counts(a: dict) -> None:
    print("month %s · %d rows · %d employees" % (a["month"], a["rows"], a["employees"]))
    print("attendance %.1f%% · punctuality %.1f%%" % (a["attendanceRate"], a["punctuality"]))
    print("data findings: %s" % (json.dumps(a["findingCounts"], sort_keys=True) or "{}"))
    print("payroll: %d employees, %d issues" % (a["payroll"]["employees"], len(a["payroll"]["issues"])))
    print("duplicate punches: %d" % len(a["duplicateClientIds"]))
    print("overall: %s" % ("OK" if a["ok"] else "NEEDS ATTENTION"))


def cmd_check(ns) -> int:
    data = json.load(open(ns.input, encoding="utf-8"))
    a = audit(data, ns.month or _guess_month(data))
    _print_counts(a)
    if ns.json:
        json.dump(a, sys.stdout, indent=2, default=str)
    return 0 if a["ok"] or not ns.strict else 2


def cmd_report(ns) -> int:
    data = json.load(open(ns.input, encoding="utf-8"))
    rows = data.get("rows") or []
    os.makedirs(ns.out, exist_ok=True)
    people = analytics.person_stats(rows)
    files = {
        "attendance_register.csv": reports.to_csv(reports.REGISTER_HEADER, reports.register_rows(rows)),
        "monthly_summary.csv": reports.to_csv(reports.SUMMARY_HEADER, reports.summary_rows(people)),
    }
    pay = (data.get("payout") or {}).get("rows") or []
    if pay:
        files["payout.csv"] = reports.to_csv(reports.PAYOUT_HEADER, reports.payout_rows(pay))
    for name, text in files.items():
        with open(os.path.join(ns.out, name), "w", encoding="utf-8", newline="") as f:
            f.write(text)
    if ns.xlsx:
        sheets = {"Register": (reports.REGISTER_HEADER, list(reports.register_rows(rows))),
                  "Summary": (reports.SUMMARY_HEADER, list(reports.summary_rows(people)))}
        if pay:
            sheets["Payout"] = (reports.PAYOUT_HEADER, list(reports.payout_rows(pay)))
        if not reports.write_xlsx(os.path.join(ns.out, "attendance.xlsx"), sheets):
            print("openpyxl is not installed — Excel file skipped (CSV files written)")
    print("wrote %d files to %s" % (len(files) + (1 if ns.xlsx else 0), ns.out))
    return 0


def cmd_nightly(ns) -> int:
    url, key = os.environ.get("OC_API_URL", ""), os.environ.get("OC_SYNC_KEY", "")
    if not url or not key:
        print("OC_API_URL / OC_SYNC_KEY are not set — nothing to do. "
              "See APPS_SCRIPT_PATCH.md part C to switch the nightly audit on.")
        return 0
    month = ns.month or dt.date.today().strftime("%Y-%m")
    try:
        client = AppsScriptClient(url, key)
        data = client.export_month(month)
        a = audit(data, month)
        _print_counts(a)
        client.write_audit(month, a)
        print("audit written to the PY_Audit tab")
    except SheetsError as e:
        print("nightly audit failed: %s" % e)
        return 1
    return 0


def _guess_month(data: dict) -> str:
    rows = data.get("rows") or []
    return (str(rows[0].get("date"))[:7] if rows else dt.date.today().strftime("%Y-%m"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="oc_attendance", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="validate a month export")
    c.add_argument("--input", required=True)
    c.add_argument("--month")
    c.add_argument("--json", action="store_true", help="print the full audit as JSON")
    c.add_argument("--strict", action="store_true", help="exit 2 when anything needs attention")
    c.set_defaults(fn=cmd_check)
    r = sub.add_parser("report", help="write CSV / Excel reports")
    r.add_argument("--input", required=True)
    r.add_argument("--out", default="out")
    r.add_argument("--xlsx", action="store_true")
    r.set_defaults(fn=cmd_report)
    n = sub.add_parser("nightly", help="audit this month via the Apps Script backend")
    n.add_argument("--month")
    n.set_defaults(fn=cmd_nightly)
    ns = ap.parse_args(argv)
    return ns.fn(ns)


if __name__ == "__main__":
    sys.exit(main())
