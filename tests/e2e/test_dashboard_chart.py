"""The advanced trend chart and the metric cards: interactive, and every number
traceable to the attendance rows (nothing invented)."""
import datetime as dt


def _open(make_app, **kw):
    app = make_app(**kw).open()
    app.page.wait_for_selector("#dbTrend .tr-svg", timeout=15000)
    app.page.wait_for_selector("#dbAna .kpis", timeout=15000)
    app.page.wait_for_timeout(900)
    return app


def _day_counts(backend, date):
    rows = [r for r in backend.rows if r["date"] == date]
    return {"present": sum(r["status"] in ("Present", "Working") for r in rows),
            "half": sum(r["status"] == "Half Day" for r in rows),
            "absent": sum(r["status"] == "Absent" for r in rows),
            "leave": sum(r["status"] == "Paid Leave" for r in rows),
            "late": sum(bool(r["late"]) for r in rows)}


def test_tooltip_numbers_come_from_the_rows(make_app):
    app = _open(make_app)
    pts = app.page.evaluate("() => DB_TR_POINTS")
    assert len(pts) >= 20
    for p in pts:
        c = _day_counts(app.backend, p["d"])
        assert (p["p"], p["h"], p["a"], p["l"], p["lt"]) == (c["present"], c["half"], c["absent"], c["leave"], c["late"]), p["d"]
        exp = c["present"] + c["half"] + c["absent"] + c["leave"]
        assert p["e"] == exp and p["r"] == round((c["present"] + c["half"]) / exp * 1000) / 10
    # days with nobody expected are left out, not drawn as zero
    sundays = [p for p in pts if dt.date.fromisoformat(p["d"]).weekday() == 6]
    assert sundays == [] or all(p["e"] > 0 for p in sundays)


def test_hover_shows_rich_tooltip(make_app):
    app = _open(make_app)
    app.page.locator("#dbTrend .tr-svg").scroll_into_view_if_needed()
    app.page.wait_for_timeout(300)
    box = app.page.locator("#dbTrend .tr-svg").bounding_box()
    app.page.mouse.move(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.5)
    app.page.wait_for_selector("#dbTrend .tr-tip", state="visible", timeout=3000)
    tip = app.page.inner_text("#dbTrend .tr-tip")
    for word in ("attendance", "Present", "Absent", "Late"):
        assert word in tip
    assert "vs " in tip                                     # previous-period comparison
    assert app.page.eval_on_selector("#dbTrend .tr-cross", "e => e.style.display") == "block"
    app.shot("chart-tooltip")
    app.page.mouse.move(5, 5)
    app.page.wait_for_timeout(200)
    assert not app.page.locator("#dbTrend .tr-tip").is_visible()


def test_ranges_series_mode_and_compare(make_app):
    app = _open(make_app)
    for span, n in (("7", 7), ("90", 90)):
        app.page.evaluate("s => dbTrSet('span', s)", span)
        app.page.wait_for_selector("#dbTrend .tr-svg", timeout=10000)
        app.page.wait_for_timeout(300)
        assert ("Last %d days" % n) in app.page.inner_text("#dbTrendSub")
        days = app.page.evaluate("() => DB_TR_POINTS.map(p => p.d)")
        assert days[-1] == str(app.backend.today) or days[-1] <= str(app.backend.today)
        first = dt.date.fromisoformat(days[0])
        assert (app.backend.today - first).days <= n - 1
    app.page.evaluate("() => dbTrSet('span', 'month')")
    app.page.wait_for_selector("#dbTrend .tr-svg")
    assert app.page.evaluate("() => DB_TR_POINTS.every(p => p.d.slice(0,7) === S.month)")
    app.page.evaluate("() => { dbTrSet('span','custom'); }")
    app.page.wait_for_selector(".tr-dates input")
    app.page.evaluate("() => { dbTr.from = ocAddDays(ocToday(), -10); dbTr.to = ocAddDays(ocToday(), -3); dbTrendLoad(); }")
    app.page.wait_for_timeout(500)
    d = app.page.evaluate("() => DB_TR_POINTS.map(p => p.d)")
    assert d[0] >= str(app.backend.today - dt.timedelta(days=10)) and d[-1] <= str(app.backend.today - dt.timedelta(days=3))
    # series toggles
    app.page.evaluate("() => dbTrSet('span','30')")
    app.page.wait_for_selector("#dbTrend .tr-svg")
    assert app.page.locator("#dbTrend .tr-layer").count() == 4          # present, half, leave, absent
    app.page.evaluate("() => dbTrToggle('present')")
    assert app.page.locator("#dbTrend .tr-layer").count() == 3
    app.page.evaluate("() => dbTrToggle('present')")
    assert app.page.locator("#dbTrend .tr-rate").count() == 1 and app.page.locator("#dbTrend .tr-avg").count() == 1
    assert app.page.locator("#dbTrend .tr-heat").count() == len(app.page.evaluate("() => DB_TR_POINTS"))
    # rate view: no headcount bands, the rate line with its area
    app.page.evaluate("() => dbTrSet('mode','rate')")
    assert app.page.locator("#dbTrend .tr-layer").count() == 0
    assert app.page.locator("#dbTrend .tr-rate").count() == 1 and app.page.locator("#dbTrend .tr-area").count() == 1
    app.shot("chart-rate")
    # compare overlay
    app.page.evaluate("() => dbTrSet('mode','flow')")
    assert app.page.locator("#dbTrend .tr-prev").count() == 1
    app.page.evaluate("() => dbTrSet('compare', false)")
    assert app.page.locator("#dbTrend .tr-prev").count() == 0
    assert app.real_errors() == []


def test_cards_show_real_previous_period(make_app):
    app = _open(make_app)
    cards = app.page.locator("#dbAna .kpis .kpi")
    assert cards.count() == 4
    first = cards.nth(0)
    assert "kpi-feat" in first.get_attribute("class")
    assert first.locator(".delta").count() == 1 and first.locator(".kring").count() == 1
    assert "Previous period" in first.inner_text()
    # the card's figure equals the analytics computed from the same rows
    st = app.page.evaluate("() => DB_STATS.stats.tot")
    app.page.wait_for_timeout(900)   # count-up animation
    assert str(st["rate"]).rstrip("0").rstrip(".") in first.locator(".kv").inner_text()
    for i in range(4):
        assert cards.nth(i).locator(".spark").count() == 1
    # sparkline hover shows a labelled value
    cards.nth(2).scroll_into_view_if_needed()
    app.page.wait_for_timeout(300)
    sp = cards.nth(2).locator(".spark").bounding_box()
    app.page.mouse.move(sp["x"] + sp["width"] * .6, sp["y"] + sp["height"] / 2)
    app.page.wait_for_timeout(200)
    assert app.page.locator("#barTip").is_visible() and "absent" in app.page.inner_text("#barTip")
    app.shot("cards-analytics")


def test_employee_dashboard_cards(make_app):
    app = make_app(email="mohit@oakcraft.in").open()
    app.page.wait_for_selector("#main .kpi-feat", timeout=10000)
    assert app.page.locator("#main .kpis").first.locator(".kpi").count() == 4
    app.page.wait_for_timeout(1500)
    app.shot("employee-dashboard")
    assert app.real_errors() == []


def test_mobile_chart_and_cards(make_app):
    app = make_app(viewport={"width": 390, "height": 844}).open()
    app.page.wait_for_selector("#dbTrend .tr-svg", timeout=15000)
    app.page.locator("#dbTrend").scroll_into_view_if_needed()
    app.page.wait_for_timeout(800)
    box = app.page.locator("#dbTrend .tr-svg").bounding_box()
    app.page.mouse.click(box["x"] + 60, box["y"] + box["height"] / 2)     # tap
    app.page.wait_for_selector("#dbTrend .tr-tip", state="visible", timeout=3000)
    app.shot("phone-chart")
    # nothing wider than the screen except the chart's own scroller
    over = app.page.evaluate("() => document.documentElement.scrollWidth - innerWidth")
    assert over <= 1
