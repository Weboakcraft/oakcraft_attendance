"""A fake Apps Script backend for browser tests.

It answers the same actions, with the same reply shapes, as the live
Code.gs, using made-up employees. Nothing here ever talks to the real
Google Sheet. The punch handler copies the live rules from
APPS_SCRIPT_PATCH.md (100 m, +-50 m, clientId de-duplication,
clientTime) so the tests exercise the same contract the backend enforces.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import random
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")   # the Apps Script project runs on India time

OFFICE = {"lat": 28.7398, "lng": 77.0546, "radius": 100}

PEOPLE = [
    # name, code, email, role, type, timing, dept
    ("Ankush Goswami", "OC001", "mis@oakcraft.in", "Admin", "Staff", "09:30", "MIS"),
    ("Riya Sharma", "OC002", "riya@oakcraft.in", "HR", "Staff", "09:30", "HR"),
    ("Mohit Verma", "OC003", "mohit@oakcraft.in", "Employee", "Labour", "09:00", "Production"),
    ("Sunil Kumar", "OC004", "sunil@oakcraft.in", "Employee", "Labour", "09:00", "Production"),
    ("Pooja Rani", "OC005", "pooja@oakcraft.in", "Employee", "Staff", "10:00", "Accounts"),
    ("Imran Khan", "OC006", "imran@oakcraft.in", "Employee", "Worker", "09:00", "Upholstery"),
    ("Neha Singh", "OC007", "neha@oakcraft.in", "Employee", "Staff", "09:30", "Sales"),
    ("Deepak Yadav", "OC008", "deepak@oakcraft.in", "Employee", "Worker", "09:00", "Dispatch"),
]


def _hm(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def _hours_text(h: float) -> str:
    hh = int(h)
    mm = round((h - hh) * 60)
    return f"{hh}h {mm:02d}m"


class MockBackend:
    def __init__(self, me_email: str = "mis@oakcraft.in", today: dt.date | None = None,
                 client_time: bool = True, seed: int = 7):
        self.today = today or dt.date.today()
        self.me_email = me_email
        self.client_time = client_time
        self.rng = random.Random(seed)
        self.punch_log: list[dict] = []      # every punch row written (the "sheet")
        self.seen_client_ids: set[str] = set()
        self.calls: list[str] = []
        self.version = 1
        self.payroll = None          # set of emails on the payroll -> caps.payslip (None = old backend, no flag)
        self.type_override = {}      # email -> employee type, for tests

        self.fail_next: int = 0              # simulate dropped requests
        self.rows = self._build_rows()
        self.leaves = [
            {"id": "LV1", "name": "Neha Singh", "email": "neha@oakcraft.in", "type": "Casual Leave",
             "start": str(self.today + dt.timedelta(days=2)), "end": str(self.today + dt.timedelta(days=3)),
             "days": 2, "status": "Pending", "remarks": "Mam me aaj nhi aa paunga, family function ke liye gaon ja raha hu. Monday se regular aaunga.", "approvedBy": ""},
            {"id": "LV2", "name": "Sunil Kumar", "email": "sunil@oakcraft.in", "type": "Sick Leave",
             "start": str(self.today - dt.timedelta(days=6)), "end": str(self.today - dt.timedelta(days=6)),
             "days": 1, "status": "Approved", "remarks": "Fever", "approvedBy": "riya@oakcraft.in"},
            {"id": "LV3", "name": "Imran Khan", "email": "imran@oakcraft.in", "type": "Paid Leave",
             "start": str(self.today - dt.timedelta(days=12)), "end": str(self.today - dt.timedelta(days=11)),
             "days": 2, "status": "Rejected", "remarks": "Shaadi me jaana hai", "approvedBy": "riya@oakcraft.in"},
            {"id": "LV4", "name": "Mohit Verma", "email": "mohit@oakcraft.in", "type": "Casual Leave",
             "start": str(self.today + dt.timedelta(days=5)), "end": str(self.today + dt.timedelta(days=5)),
             "days": 1, "status": "Pending", "remarks": "", "approvedBy": ""},
        ]
        self.holidays = [{"date": f"{self.today.year}-12-25", "name": "Christmas", "type": "Festival Holiday"}]
        self.settings = {"per_day_rate_basis": "calendar_days", "employee_payslip_visibility": "final_only",
                         "email_notifications": "on"}

    # ------------------------------------------------------------------ data
    def _person(self, email):
        for p in PEOPLE:
            if p[2] == email:
                return p
        return None

    def _build_rows(self):
        rows = []
        start = self.today - dt.timedelta(days=75)
        d = start
        while d <= self.today:
            for name, code, email, role, typ, timing, dept in PEOPLE:
                th, tm = map(int, timing.split(":"))
                shift = th * 60 + tm
                r = {"date": str(d), "name": name, "code": code, "email": email, "timing": timing,
                     "punchIn": "", "punchOut": "", "hours": 0, "hoursText": "", "late": False,
                     "photoIn": "", "photoOut": "", "mapIn": "", "mapOut": ""}
                if d.weekday() == 6:
                    r["status"] = "Week Off"
                else:
                    x = self.rng.random()
                    if x < 0.06:
                        r["status"] = "Absent"
                    elif x < 0.09:
                        r["status"] = "Paid Leave"
                    else:
                        arrive = shift + self.rng.randint(-15, 40)
                        late = arrive > shift + 10
                        half = x > 0.95
                        stay = (4.5 if half else self.rng.uniform(7.8, 10.2)) * 60
                        r["punchIn"] = _hm(arrive)
                        r["late"] = late
                        if d == self.today:
                            r["status"] = "Working"
                        else:
                            r["punchOut"] = _hm(int(arrive + stay))
                            r["hours"] = round(stay / 60, 2)
                            r["hoursText"] = _hours_text(stay / 60)
                            r["status"] = "Half Day" if half else "Present"
                        r["mapIn"] = f"https://maps.google.com/?q={OFFICE['lat']},{OFFICE['lng']}"
                rows.append(r)
            d += dt.timedelta(days=1)
        # the signed-in admin has not punched today, so the punch tests start clean
        for r in rows:
            if r["email"] == self.me_email and r["date"] == str(self.today):
                r.update(status="Absent", punchIn="", punchOut="", late=False, hours=0, hoursText="")
        return rows

    def _users(self):
        return [{"name": n, "code": c, "email": e, "role": ro, "type": t, "timing": ti, "department": de,
                 "designation": de + " Executive", "status": "Active", "weekOffDay": "Sunday",
                 "basicSalary": 18000 + i * 1500, "phone": "98100000%02d" % i}
                for i, (n, c, e, ro, t, ti, de) in enumerate(PEOPLE)]

    def _today_row(self, email):
        for r in self.rows:
            if r["email"] == email and r["date"] == str(self.today):
                return r
        return None

    def _today(self):
        r = self._today_row(self.me_email)
        punches = [p for p in self.punch_log if p["email"] == self.me_email and p["date"] == str(self.today)]
        return {"date": str(self.today), "punchedIn": bool(r and r["punchIn"] and not r["punchOut"]),
                "punches": [{"type": p["type"], "time": p["time"], "photo": ""} for p in punches],
                "status": r["status"] if r else "Absent"}

    # --------------------------------------------------------------- actions
    def handle(self, body: dict) -> dict:
        action = body.get("action")
        self.calls.append(action)
        if action in ("punch", "applyLeave", "decideLeave", "saveSettings"):
            self.version += 1
        payload = body.get("payload") or {}
        fn = getattr(self, "a_" + str(action), None)
        if fn is None:
            return {"ok": False, "error": "Unknown action: %s" % action}
        try:
            return {"ok": True, "data": fn(payload)}
        except ValueError as e:
            return {"ok": False, "error": str(e)}

    def a_bootstrap(self, p):
        """init + dashboard in one round trip, like the live backend."""
        return {"init": self.a_init({}), "dashboard": self.a_getDashboard({"month": p.get("month")})}

    def a_batch(self, p):
        """Several reads in one request, like the live backend's batch action."""
        out = {}
        for w in p.get("actions") or []:
            fn = getattr(self, "a_" + str(w.get("action")), None)
            if not fn:
                out[w.get("key")] = {"ok": False, "error": "Unknown action"}
                continue
            try:
                out[w.get("key")] = {"ok": True, "data": fn(w.get("payload") or {})}
            except ValueError as e:
                out[w.get("key")] = {"ok": False, "error": str(e)}
        return out

    def a_ping(self, p):
        # the live backend returns a data-version stamp that changes on every save
        return {"pong": True, "v": "v%d" % self.version}

    def a_init(self, p):
        n, c, e, ro, t, ti, de = self._person(self.me_email)
        caps = {"dayReportShare": True}
        if self.client_time:
            caps["clientTime"] = True
        if self.payroll is not None:
            caps["payslip"] = e in self.payroll
        t = self.type_override.get(e, t)
        return {"profile": {"name": n, "code": c, "email": e, "role": ro, "type": t, "timing": ti,
                            "department": de},
                "today": self._today(), "leaveTypes": ["Casual Leave", "Sick Leave", "Paid Leave"],
                "geofence": dict(OFFICE), "caps": caps}

    def a_getDashboard(self, p):
        month = p.get("month") or str(self.today)[:7]
        mine = [r for r in self.rows if r["email"] == self.me_email and r["date"].startswith(month)]
        my = {"present": sum(r["status"] == "Present" for r in mine),
              "halfDay": sum(r["status"] == "Half Day" for r in mine),
              "absent": sum(r["status"] == "Absent" for r in mine),
              "late": sum(bool(r["late"]) for r in mine),
              "totalHours": round(sum(r["hours"] for r in mine), 1),
              "trend": [{"date": r["date"], "hours": r["hours"]} for r in mine],
              "todayStatus": self._today_row(self.me_email)}
        today = [r for r in self.rows if r["date"] == str(self.today)]

        def day_counts(rs):
            return {"present": sum(r["status"] in ("Present", "Working") for r in rs),
                    "halfDay": sum(r["status"] == "Half Day" for r in rs),
                    "absent": sum(r["status"] == "Absent" for r in rs),
                    "leave": sum(r["status"] == "Paid Leave" for r in rs)}
        trend = []
        for k in range(13, -1, -1):
            ds = str(self.today - dt.timedelta(days=k))
            trend.append({"date": ds, **day_counts([r for r in self.rows if r["date"] == ds])})
        c = day_counts(today)
        team = {"total": len(PEOPLE), "present": c["present"], "halfDay": c["halfDay"], "absent": c["absent"],
                "onLeave": c["leave"], "weekOff": sum(r["status"] == "Week Off" for r in today),
                "late": sum(bool(r["late"]) for r in today), "rows": today, "trend": trend}
        role = self._person(self.me_email)[3]
        is_hr = role in ("HR", "Admin")
        return {"isHR": is_hr, "my": my, "team": team if is_hr else None, "today": str(self.today),
                "pendingLeaves": sum(l["status"] == "Pending" for l in self.leaves), "myPendingLeaves": 0}

    def a_getReports(self, p):
        month = p.get("month") or str(self.today)[:7]
        role = self._person(self.me_email)[3]
        rows = [r for r in self.rows if r["date"].startswith(month)]
        if role not in ("HR", "Admin"):
            rows = [r for r in rows if r["email"] == self.me_email]
        return {"rows": rows}

    def a_getUsers(self, p):
        return {"users": self._users()}

    def a_getLeaves(self, p):
        if self._person(self.me_email)[3] not in ("HR", "Admin"):
            return {"leaves": [l for l in self.leaves if l["email"] == self.me_email], "users": []}
        return {"leaves": self.leaves, "users": self._users()}

    def a_applyLeave(self, p):
        # the app sends leaveType / startDate / endDate / remarks
        p = {"type": p.get("leaveType") or p.get("type"), "start": p.get("startDate") or p.get("start"),
             "end": p.get("endDate") or p.get("end"), "reason": p.get("remarks") or p.get("reason", "")}
        if not p.get("type") or not p.get("start"):
            raise ValueError("Leave type and dates are required")
        lid = "LV%d" % (len(self.leaves) + 1)
        n = self._person(self.me_email)[0]
        self.leaves.append({"id": lid, "name": n, "email": self.me_email, "type": p["type"],
                            "start": p["start"], "end": p.get("end") or p["start"], "days": 1,
                            "status": "Pending", "remarks": p.get("reason", ""), "approvedBy": ""})
        return {"id": lid}

    def a_decideLeave(self, p):
        for l in self.leaves:
            if l["id"] == p.get("id"):
                l["status"] = p.get("status") or p.get("decision") or "Approved"
                return {"ok": True}
        raise ValueError("Leave not found")

    def _payout_rows(self, month):
        out = []
        for u in self._users():
            mine = [r for r in self.rows if r["email"] == u["email"] and r["date"].startswith(month)]
            absent = sum(r["status"] == "Absent" for r in mine)
            half = sum(r["status"] == "Half Day" for r in mine)
            late = sum(bool(r["late"]) for r in mine)
            total = 30
            payable = total - absent - half * 0.5
            per_day = round(u["basicSalary"] / total, 2)
            gross = round(per_day * payable)
            ot_h = round(sum(max(0, r["hours"] - 9) for r in mine), 1)
            ot_amt = 0 if u["type"] == "Staff" else round(ot_h * 80)
            late_ded = max(0, late - 3) // 3 * round(per_day / 2)
            adv = 1000 if u["code"] == "OC004" else 0
            out.append({"name": u["name"], "code": u["code"], "email": u["email"], "type": u["type"],
                        "department": u["department"], "designation": u["designation"], "month": month,
                        "basicSalary": u["basicSalary"], "totalDays": total, "elapsedDays": total,
                        "workingDays": 26, "elapsedWorkingDays": 26, "absent": absent, "halfDays": half,
                        "lateDays": late, "chargeableLate": max(0, late - 3), "paidLeave": 1,
                        "paidLeaveBalance": 1, "paidLeaveOpening": 0, "paidLeaveUsed": 0, "paidHalfLeft": True,
                        "weekOff": 4, "festival": 0, "payableDays": payable, "perDay": per_day,
                        "gross": gross, "overtimeHours": ot_h, "overtimeRate": 80, "overtimeAmount": ot_amt,
                        "overtimeExcluded": u["type"] == "Staff", "advance": adv, "lateDeduction": late_ded,
                        "net": gross + ot_amt - adv - late_ded, "saved": False})
        return out

    def a_getPayout(self, p):
        return {"rows": self._payout_rows(p.get("month") or str(self.today)[:7]), "basis": "calendar_days"}

    def a_getMyPayout(self, p):
        rows = [r for r in self._payout_rows(p.get("month") or str(self.today)[:7]) if r["email"] == self.me_email]
        return {"row": rows[0] if rows else None, "status": "Draft", "latestFinal": None}

    def a_getEditQuota(self, p):
        return {"canEditPayout": True, "payoutLimit": 3, "payout": {}, "report": {}, "reportPerPunch": 3}

    def a_getSettings(self, p):
        return {"settings": self.settings, "holidays": self.holidays, **self.settings}

    def a_getHolidays(self, p):
        return {"holidays": self.holidays}

    def a_getAudit(self, p):
        return {"rows": []}

    def a_getAccessRequests(self, p):
        return {"requests": []}

    def a_saveSettings(self, p):
        self.settings.update({k: v for k, v in p.items() if k in self.settings})
        return {"ok": True}

    # ----------------------------------------------------------------- punch
    @staticmethod
    def _dist(lat1, lng1, lat2, lng2):
        r, rad = 6371000, math.pi / 180
        dla, dlo = (lat2 - lat1) * rad, (lng2 - lng1) * rad
        a = math.sin(dla / 2) ** 2 + math.cos(lat1 * rad) * math.cos(lat2 * rad) * math.sin(dlo / 2) ** 2
        return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    def a_punch(self, p):
        cid = p.get("clientId")
        if cid and cid in self.seen_client_ids:
            return {"duplicate": True, "type": "Punch In", "time": ""}

        lat, lng, acc = p.get("lat"), p.get("lng"), p.get("accuracy")
        if lat is None or lng is None:
            raise ValueError("PUNCH: Location missing")
        if not (isinstance(acc, (int, float)) and acc > 0):
            raise ValueError("PUNCH: GPS accuracy missing")
        d = self._dist(lat, lng, OFFICE["lat"], OFFICE["lng"])
        if d > OFFICE["radius"]:
            raise ValueError("PUNCH: You are %dm from office — allowed %dm" % (round(d), OFFICE["radius"]))
        if not (acc <= 50 or d + acc <= OFFICE["radius"]):          # same rule as APPS_SCRIPT_PATCH part B
            raise ValueError("PUNCH: GPS accuracy must be ±50m or better")
        when = dt.datetime.now(IST)
        if self.client_time and p.get("clientTime") and p.get("offline") is True:
            ct = dt.datetime.fromisoformat(str(p["clientTime"]).replace("Z", "+00:00")).astimezone(IST)
            drift = (when - ct).total_seconds()
            if -180 <= drift <= 18 * 3600:
                when = ct
        row = self._today_row(self.me_email)
        typ = "Punch Out" if (row and row["punchIn"] and not row["punchOut"]) else "Punch In"
        t = when.strftime("%H:%M")
        if typ == "Punch In":
            row.update(punchIn=t, status="Working", late=False)
        else:
            row.update(punchOut=t, status="Present")
        if cid:
            self.seen_client_ids.add(cid)
        self.punch_log.append({"email": self.me_email, "date": str(self.today), "type": typ, "time": t,
                               "clientId": cid, "lat": lat, "lng": lng, "accuracy": acc})
        return {"type": typ, "time": t}


def reply(backend: MockBackend, raw: str) -> str:
    try:
        body = json.loads(raw or "{}")
    except ValueError:
        body = {}
    return json.dumps(backend.handle(body))
