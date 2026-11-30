"""Dashboard: the old trend chart is gone; the analytics section (cards +
team heatmap) defaults to the current calendar month and follows a custom
date range. Every number comes from the attendance rows."""
import datetime as dt

HEAT = ".card:has(h3:has-text('Team attendance heatmap'))"


def _open(make_app, **kw):
    app = make_app(**kw).open()
    app.page.wait_for_selector("#dbAna .kpis", timeout=15000)
    app.page.wait_for_timeout(900)
    return app


def _heat_dates(app):
    return app.page.evaluate("() => dbDates(DB_STATS.range.from, DB_STATS.range.to)")


def test_first_chart_is_removed(make_app):
    app = _open(make_app)
    assert app.page.locator("#dbTrend, .tr-card, .tr-panel, #dbTrTools").count() == 0
    assert "Attendance trend" not in app.page.inner_text("#main")
    assert app.page.evaluate("() => typeof dbTrendLoad") == "undefined"
    assert app.page.locator(HEAT).count() == 1
    assert app.real_errors() == []


def test_defaults_to_current_month(make_app):
    app = _open(make_app)
    today = app.backend.today
    r = app.page.evaluate("() => DB_STATS.range")
    assert r["from"] == today.replace(day=1).isoformat() and r["to"] == today.isoformat()
    assert app.page.locator("#dbAnaRange .seg button.on").inner_text() == "This month"
    sub = app.page.locator(HEAT + " .chart-sub").inner_text()
    assert today.strftime("%B") in sub and "30 days" not in sub
    assert len(_heat_dates(app)) == today.day          # one column per day of the month so far
    app.page.locator(HEAT).scroll_into_view_if_needed()
    app.shot("heatmap-month")


def test_heatmap_rates_match_the_rows(make_app):
    app = _open(make_app)
    people = app.page.evaluate("() => DB_STATS.stats.people.map(p => ({e:p.email, rate:p.rate, present:p.present, absent:p.absent}))")
    month = app.backend.today.strftime("%Y-%m")
    assert people
    for p in people:
        rows = [r for r in app.backend.rows if r["email"] == p["e"] and r["date"].startswith(month)]
        pres = sum(r["status"] in ("Present", "Working") for r in rows)
        half = sum(r["status"] == "Half Day" for r in rows)
        absn = sum(r["status"] == "Absent" for r in rows)
        assert (p["present"], p["absent"]) == (pres, absn), p["e"]
        work = pres + half + absn
        assert p["rate"] == (round((pres + half * 0.5) / work * 1000) / 10 if work else 0)


def test_custom_range_filters_everything(make_app):
    app = _open(make_app)
    t = app.backend.today
    f, to = (t - dt.timedelta(days=20)).isoformat(), (t - dt.timedelta(days=6)).isoformat()
    app.page.click("#dbAnaRange button:has-text('Custom range')")
    app.page.wait_for_selector("#dbAnaFrom")
    app.page.fill("#dbAnaFrom", f)
    app.page.dispatch_event("#dbAnaFrom", "change")
    app.page.wait_for_function("f => DB_STATS && DB_STATS.range.from === f", arg=f, timeout=10000)
    app.page.wait_for_selector("#dbAnaTo")
    app.page.fill("#dbAnaTo", to)
    app.page.dispatch_event("#dbAnaTo", "change")
    app.page.wait_for_function("t => DB_STATS && DB_STATS.range.to === t", arg=to, timeout=10000)
    app.page.wait_for_timeout(400)
    r = app.page.evaluate("() => DB_STATS.range")
    assert (r["from"], r["to"]) == (f, to)
    dates = _heat_dates(app)
    assert dates[0] == f and dates[-1] == to and len(dates) == 15
    # the cards follow the same period
    tot = app.page.evaluate("() => DB_STATS.stats.tot")
    rows = [x for x in app.backend.rows if f <= x["date"] <= to]
    assert tot["absent"] == sum(x["status"] == "Absent" for x in rows)
    assert tot["late"] == sum(bool(x["late"]) for x in rows)
    app.page.locator(HEAT).scroll_into_view_if_needed()
    app.shot("heatmap-custom")
    app.page.click("#dbAnaRange button:has-text('This month')")
    app.page.wait_for_function("t => DB_STATS.range.from === t", arg=t.replace(day=1).isoformat(), timeout=10000)
    assert app.real_errors() == []


def test_custom_range_is_sanitised(make_app):
    app = _open(make_app)
    t = app.backend.today
    # picked backwards and into the future
    app.page.evaluate("([a,b]) => { dbAna.span='custom'; dbAna.from=a; dbAna.to=b; dbAnalytics(); }",
                      [(t + dt.timedelta(days=9)).isoformat(), (t - dt.timedelta(days=5)).isoformat()])
    app.page.wait_for_timeout(700)
    r = app.page.evaluate("() => DB_STATS.range")
    assert r["from"] == (t - dt.timedelta(days=5)).isoformat() and r["to"] == t.isoformat()
    # longer than 62 days
    app.page.evaluate("([a,b]) => { dbAna.from=a; dbAna.to=b; dbAnalytics(); }",
                      [(t - dt.timedelta(days=74)).isoformat(), t.isoformat()])
    app.page.wait_for_timeout(900)
    assert len(_heat_dates(app)) == 62
    assert "62 days" in app.page.inner_text("#dbAnaRange")


def test_cards_show_real_figures(make_app):
    app = _open(make_app)
    cards = app.page.locator("#dbAna .kpis .kpi")
    assert cards.count() == 4
    first = cards.nth(0)
    assert "kpi-feat" in first.get_attribute("class")
    st = app.page.evaluate("() => DB_STATS.stats.tot")
    assert str(st["rate"]).rstrip("0").rstrip(".") in first.locator(".kv").inner_text()


def test_employee_dashboard_cards(make_app):
    app = make_app(email="mohit@oakcraft.in").open()
    app.page.wait_for_selector("#main .kpi-feat", timeout=10000)
    assert app.page.locator("#main .kpis").first.locator(".kpi").count() == 4
    app.page.wait_for_timeout(1200)
    app.shot("employee-dashboard")
    assert app.real_errors() == []


def test_mobile_dashboard(make_app):
    app = _open(make_app, viewport={"width": 390, "height": 844})
    app.page.click("#dbAnaRange button:has-text('Custom range')")
    app.page.wait_for_selector("#dbAnaFrom")
    app.page.locator("#dbAnaRange").scroll_into_view_if_needed()
    app.shot("phone-range")
    assert app.page.evaluate("() => document.documentElement.scrollWidth - innerWidth") <= 1
