"""Unit tests for the Python engine, plus parity with the app's JavaScript."""
import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "e2e"))
from mock_backend import MockBackend  # noqa: E402

import jsbridge  # noqa: E402
from oc_attendance import analytics, cli, geo, payroll, reports, rules, validation  # noqa: E402
from oc_attendance.timeparse import date_range, fmt_12h, parse_hm  # noqa: E402

needs_node = pytest.mark.skipif(not jsbridge.node_available(), reason="node not installed")


# ---------------------------------------------------------------- time parsing
@pytest.mark.parametrize("v,hm", [
    ("09:30", (9, 30)), ("9:30:59", (9, 30)), ("9:30 AM", (9, 30)), ("12:05 AM", (0, 5)),
    ("12:05 PM", (12, 5)), ("7:15 pm", (19, 15)), (0.395833, (9, 30)), (9.5, (9, 30)),
    ("Sat Dec 30 1899 09:30:00 GMT+0530 (India Standard Time)", (9, 30)),
    ("2026-11-29T04:00:00Z", (9, 30)), ("2026-11-29 09:30", (9, 30)),
    ("in at 10:45", (10, 45)), ("", None), (None, None), ("abc", None), ("25:00", None),
])
def test_parse_hm(v, hm):
    assert parse_hm(v) == hm


@needs_node
def test_parse_hm_matches_javascript():
    samples = ["09:30", "9:30 AM", "12:00 AM", "12:59 PM", "11:59 pm", 0.5, 0.395833, 9.5, 23.99,
               "Sat Dec 30 1899 09:30:00 GMT+0530", "2026-11-29T04:00:00Z", "2026-11-29T09:30:00+05:30",
               "1899-12-30T04:00:00.000Z", "shift 8:05", "", "nonsense", "10:61"]
    js = jsbridge.run(["ocParseHM"], "DATA.map(v => ocParseHM(v))", samples)
    py = [list(parse_hm(v)) if parse_hm(v) else None for v in samples]
    assert py == js


def test_fmt_and_range():
    assert fmt_12h("13:05") == "1:05 PM" and fmt_12h("00:10") == "12:10 AM" and fmt_12h("") == ""
    assert date_range("2026-11-29", "2026-12-02") == ["2026-11-29", "2026-11-30", "2026-12-01", "2026-12-02"]
    assert len(date_range("2026-01-01", "2026-12-31")) == 62


# ----------------------------------------------------------------------- geo
OFFICE = {"lat": 28.7398, "lng": 77.0546, "radius": 100}


def north(m):
    return OFFICE["lat"] + m / 111195.0


def test_geofence_rules_match_the_app():
    assert geo.MAX_RADIUS_M == 100 and geo.MAX_ACC_M == 50
    assert geo.evaluate(north(60), OFFICE["lng"], 20, OFFICE).ok
    assert geo.evaluate(north(120), OFFICE["lng"], 5, OFFICE).reason == "far"
    assert geo.evaluate(north(60), OFFICE["lng"], 51, OFFICE).reason == "acc"
    assert geo.evaluate(north(20), OFFICE["lng"], 70, OFFICE).ok            # whole circle inside
    assert not geo.evaluate(north(31), OFFICE["lng"], 70, OFFICE).ok
    assert geo.evaluate(north(101), OFFICE["lng"], 300, OFFICE).reason == "acc"
    assert geo.evaluate(north(150), OFFICE["lng"], 5, {**OFFICE, "radius": 900}).radius == 100
    assert geo.evaluate(None, None, None, OFFICE).reason == "nofix"
    assert geo.evaluate(1, 1, 1, None).reason == "none"


@needs_node
def test_haversine_matches_javascript():
    pts = [[28.7398, 77.0546, 28.7407, 77.0546], [19.07, 72.87, 28.61, 77.20], [0.1, 0.1, -0.1, -0.1]]
    js = jsbridge.run(["haversineM"], "DATA.map(p => haversineM(p[0],p[1],p[2],p[3]))", pts)
    for p, j in zip(pts, js):
        assert abs(geo.haversine_m(*p) - j) < 1e-6


# --------------------------------------------------------------------- rules
def test_hours_late_early_overtime():
    r = {"timing": "09:30", "punchIn": "09:52", "punchOut": "17:00", "status": "Present", "late": True}
    assert rules.worked_hours("09:52", "17:00") == 7.13
    assert rules.worked_hours("22:00", "06:30") == 8.5                 # night shift
    assert rules.late_minutes(r) == 22
    assert rules.early_departure_minutes(r) == 90                       # shift ends 18:30
    assert rules.overtime_hours({"hours": 10.5}) == 1.5
    assert rules.arrival_bucket(r) == "late_16_30"
    assert rules.arrival_bucket({"timing": "09:30", "punchIn": "09:15", "late": False}) == "early"


# --------------------------------------------------------- analytics + parity
@pytest.fixture(scope="module")
def month_rows():
    b = MockBackend(today=dt.date(2026, 11, 29))
    return [r for r in b.rows if r["date"].startswith("2026-11")]


@needs_node
def test_dbstats_parity_with_dashboard(month_rows):
    dates = date_range("2026-11-01", "2026-11-29")
    js = jsbridge.run(["DB_FULLDAY", "ocParseHM", "dbPct", "dbMin", "dbStats"],
                      "dbStats(DATA.rows, DATA.dates)", {"rows": month_rows, "dates": dates})
    py = analytics.stats(month_rows, dates)
    assert py["tot"] == {k: js["tot"][k] for k in py["tot"]}
    assert py["daily"] == js["daily"]
    shared = ["present", "half", "absent", "leave", "off", "late", "lateMin", "hours", "extra",
              "rate", "attended", "punct", "avgIn", "avgH"]
    jsp = {p["email"]: p for p in js["people"]}
    for p in py["people"]:
        assert {k: p[k] for k in shared} == {k: jsp[p["email"]][k] for k in shared}, p["email"]


def test_arrivals_cover_every_punch(month_rows):
    a = analytics.arrivals(month_rows)
    assert sum(a.values()) == sum(1 for r in month_rows if r["punchIn"])


# ------------------------------------------------------------------- payroll
def test_payroll_formula_and_reconcile():
    b = MockBackend(today=dt.date(2026, 11, 29))
    rows = b.a_getPayout({"month": "2026-11"})["rows"]
    rec = payroll.reconcile(rows)
    assert rec["ok"], rec["issues"]
    bad = dict(rows[0], net=rows[0]["net"] + 500)
    issues = payroll.check_row(bad)
    assert [i.field for i in issues] == ["net"]
    staff = dict(rows[0], type="Staff", overtimeAmount=999, overtimeExcluded=True)
    assert payroll.overtime_paid(staff) == 0


@needs_node
def test_rupees_in_words_matches_payslip():
    nums = [0, 7, 19, 20, 99, 100, 101, 1000, 15501, 100000, 167400, 1234567, 99999999, 123456789]
    js = jsbridge.run(["ocWords"], "DATA.map(n => ocWords(n))", nums)
    assert [payroll.rupees_in_words(n) for n in nums] == js
    assert payroll.rupees_in_words(167400) == "One Lakh Sixty Seven Thousand Four Hundred"


# ---------------------------------------------------------------- validation
def test_validation_finds_problems_and_stays_quiet_on_clean_data(month_rows):
    clean = [r for r in month_rows if r["date"] < "2026-11-29"]
    kinds = validation.summarise(validation.check_rows(clean, today="2026-11-29"))
    assert "duplicate_day" not in kinds and "missing_punch_out" not in kinds
    bad = [
        {"date": "2026-11-10", "code": "X1", "status": "Present", "punchIn": "09:00", "punchOut": "", "hours": 0},
        {"date": "2026-11-10", "code": "X1", "status": "Present", "punchIn": "09:00", "punchOut": "18:00", "hours": 9},
        {"date": "2026-11-11", "code": "X2", "status": "Absent", "punchIn": "09:00", "punchOut": "18:00", "hours": 9},
        {"date": "2026-11-12", "code": "X3", "status": "Present", "punchIn": "09:00", "punchOut": "18:00", "hours": 4},
        {"date": "2026-12-12", "code": "X4", "status": "Present", "punchIn": "09:00", "punchOut": "18:00", "hours": 9},
        {"date": "2026-11-13", "code": "X5", "status": "Present", "punchIn": "09:00", "punchOut": "18:00", "hours": 9,
         "latIn": north(300), "lngIn": OFFICE["lng"], "accIn": 10},
    ]
    kinds = validation.summarise(validation.check_rows(bad, today="2026-11-29", office=OFFICE))
    for k in ("duplicate_day", "missing_punch_out", "absent_with_punch", "hours_mismatch", "future_date", "outside_geofence"):
        assert k in kinds, k
    assert validation.duplicate_client_ids([{"clientId": "a"}, {"clientId": "a"}, {"clientId": "b"}]) == ["a"]


# ------------------------------------------------------------------- reports
def test_csv_is_formula_safe():
    text = reports.to_csv(["Name", "Amount"], [["=HYPERLINK(\"x\")", -500], ["@SUM(A1)", "-12.5"], ["+91 98", 3]])
    assert "'=HYPERLINK" in text and "'@SUM" in text and "'+91" in text
    assert ",-500" in text and ",-12.5" in text          # plain negatives stay numbers
    assert text.startswith("﻿")


def test_cli_check_and_report(tmp_path, month_rows):
    b = MockBackend(today=dt.date(2026, 11, 29))
    data = {"rows": month_rows, "payout": b.a_getPayout({"month": "2026-11"}), "geofence": OFFICE}
    p = tmp_path / "m.json"
    p.write_text(json.dumps(data))
    assert cli.main(["check", "--input", str(p), "--month", "2026-11"]) == 0
    out = tmp_path / "out"
    assert cli.main(["report", "--input", str(p), "--out", str(out), "--xlsx"]) == 0
    assert (out / "attendance_register.csv").exists() and (out / "monthly_summary.csv").exists()
    assert (out / "payout.csv").exists()


def test_nightly_without_secrets_is_a_no_op(monkeypatch, capsys):
    monkeypatch.delenv("OC_API_URL", raising=False)
    monkeypatch.delenv("OC_SYNC_KEY", raising=False)
    assert cli.main(["nightly"]) == 0
    assert "nothing to do" in capsys.readouterr().out


def test_audit_output_contains_no_personal_data(month_rows):
    a = cli.audit({"rows": month_rows}, "2026-11", today="2026-11-29")
    blob = json.dumps(a)
    for r in month_rows[:20]:
        assert r["name"] not in blob and r["email"] not in blob
