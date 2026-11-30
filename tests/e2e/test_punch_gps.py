"""The punch screen end to end, under the field conditions that matter:
power cut, no Wi-Fi, no internet, blocked permission, inside / outside 100 m."""
import re

OFF_LAT, OFF_LNG = 28.7398, 77.0546
LABOUR = "mohit@oakcraft.in"        # location-only punch (no selfie), like the factory floor


def north(m):
    return OFF_LAT + m / 111195.0


def wait_ready(app, timeout=20000):
    app.page.wait_for_function("() => { const b=document.getElementById('punchBtn'); return b && !b.disabled; }", timeout=timeout)


def punch(app):
    app.page.click("#punchBtn")
    app.page.wait_for_function("() => { const b=document.getElementById('punchBtn'); return !b || !b.querySelector('.spin'); }", timeout=40000)
    app.page.wait_for_timeout(400)


def test_inside_radius_with_power_and_wifi(make_app):
    app = make_app(email=LABOUR, geo={"fixes": [{"lat": north(30), "lng": OFF_LNG, "accuracy": 14}]}).open("punch")
    wait_ready(app)
    assert "inside" in app.page.inner_text("#geoText")
    punch(app)
    assert len(app.backend.punch_log) == 1
    p = app.backend.punch_log[0]
    assert p["accuracy"] <= 50 and p["clientId"].startswith("pn_")
    app.shot("punch-inside")
    assert app.real_errors() == []


def test_power_cut_gps_only_slow_lock(make_app):
    # No office Wi-Fi: network-based one-shot calls fail, satellites need several
    # attempts and the first readings are poor. The punch must still go through.
    fixes = [{"lat": north(260), "lng": OFF_LNG, "accuracy": 140, "gpsOnly": True, "delay": 900},
             {"lat": north(80), "lng": OFF_LNG, "accuracy": 85, "gpsOnly": True, "delay": 900},
             {"lat": north(35), "lng": OFF_LNG, "accuracy": 31, "gpsOnly": True, "delay": 900},
             {"lat": north(50), "lng": OFF_LNG, "accuracy": 74, "gpsOnly": True, "delay": 900}]
    app = make_app(email=LABOUR, geo={"fixes": fixes, "stepMs": 300}).open("punch")
    app.page.wait_for_timeout(1500)
    assert app.page.locator("#punchBtn").is_disabled()          # poor fix: blocked, not waved through
    wait_ready(app, 30000)
    app.page.wait_for_timeout(2500)                             # the worse ±74 reading arrives…
    assert "±31m" in app.page.inner_text("#gpsText")            # …but the best one is kept
    punch(app)
    assert len(app.backend.punch_log) == 1 and app.backend.punch_log[0]["accuracy"] == 31
    app.shot("punch-powercut")
    assert app.real_errors() == []


def test_outside_radius_is_refused(make_app):
    app = make_app(email=LABOUR, geo={"fixes": [{"lat": north(160), "lng": OFF_LNG, "accuracy": 6}]}).open("punch")
    app.page.wait_for_selector("#geoText:has-text('from office')", timeout=10000)
    assert app.page.locator("#punchBtn").is_disabled()
    # even calling the punch directly is refused by the app…
    app.page.evaluate("() => { document.getElementById('punchBtn').disabled=false; return doPunch(); }")
    app.page.wait_for_timeout(1500)
    assert app.backend.punch_log == []
    assert "punch allowed only within 100m" in app.page.inner_text("#toast")
    app.shot("punch-outside")


def test_backend_also_refuses_outside_radius(make_app):
    app = make_app(email=LABOUR).open("punch")
    r = app.page.evaluate("""() => api('punch', {lat:%f, lng:%f, accuracy:5, clientId:'x1'}).then(()=>'saved', e=>e.message)""" % (north(150), OFF_LNG))
    assert "allowed 100m" in r
    r = app.page.evaluate("""() => api('punch', {lat:%f, lng:%f, accuracy:80, clientId:'x2'}).then(()=>'saved', e=>e.message)""" % (north(40), OFF_LNG))
    assert "accuracy" in r
    assert app.backend.punch_log == []


def test_permission_blocked_shows_clear_message(make_app):
    app = make_app(email=LABOUR, geo={"mode": "deny", "perm": "denied"}).open("punch")
    app.page.wait_for_selector("#gpsText:has-text('blocked')", timeout=8000)
    assert app.page.locator("#punchBtn").is_disabled()
    assert "Allow" in app.page.inner_text("#gpsText")
    app.shot("punch-denied")


def test_location_switched_off_shows_message(make_app):
    app = make_app(email=LABOUR, geo={"mode": "off"}).open("punch")
    app.page.wait_for_selector("#gpsText:has-text('switched off')", timeout=8000)
    assert app.page.locator("#punchBtn").is_disabled()


def test_no_satellites_shows_searching_with_time(make_app):
    app = make_app(email=LABOUR, geo={"mode": "timeout", "timeoutMs": 300}).open("punch")
    app.page.wait_for_selector("#gpsText:has-text('Searching for GPS')", timeout=15000)
    assert re.search(r"\d+s", app.page.inner_text("#gpsText"))
    assert "No Wi-Fi or office power is needed" in app.page.inner_text("#gpsText")


def test_internet_drop_queues_punch_and_syncs_once(make_app):
    app = make_app(email=LABOUR, geo={"fixes": [{"lat": north(20), "lng": OFF_LNG, "accuracy": 12}]}).open("punch")
    wait_ready(app)
    app.offline_api = True                                   # router dead, phone still "online"
    pressed = app.page.evaluate("() => new Date().toISOString()")
    punch(app)
    assert app.backend.punch_log == []
    assert app.page.evaluate("() => ocOutbox().length") == 1
    assert "waiting for signal" in app.page.inner_text("#todayPunches")
    app.page.wait_for_timeout(1500)
    app.offline_api = False                                  # signal back
    app.page.evaluate("() => window.dispatchEvent(new Event('online'))")
    app.page.wait_for_function("() => ocOutbox().length === 0", timeout=10000)
    app.page.wait_for_timeout(600)
    assert len(app.backend.punch_log) == 1                   # sent exactly once
    # recorded with the time the button was pressed, not the upload time
    assert app.backend.punch_log[0]["time"] == app.page.evaluate("t => new Date(t).toTimeString().slice(0,5)", pressed)
    app.page.evaluate("() => ocOutboxFlush()")                # a second flush does nothing
    assert len(app.backend.punch_log) == 1


def test_reply_lost_after_save_is_not_duplicated(make_app):
    app = make_app(email=LABOUR, geo={"fixes": [{"lat": north(20), "lng": OFF_LNG, "accuracy": 12}]}).open("punch")
    wait_ready(app)
    app.lose_replies = 1                                     # saved on the server, answer lost on the way back
    punch(app)
    assert len(app.backend.punch_log) == 1
    assert app.page.evaluate("() => ocOutbox().length") == 1  # the phone doesn't know, so it queued it
    app.page.evaluate("() => ocOutboxFlush()")
    app.page.wait_for_function("() => ocOutbox().length === 0", timeout=10000)
    assert len(app.backend.punch_log) == 1                   # clientId de-duplication: still one row


def test_old_backend_never_queues_a_punch(make_app):
    # Until the Apps Script patch is live (caps.clientTime), an offline punch is
    # refused rather than recorded at the wrong time.
    app = make_app(email=LABOUR, client_time=False,
                   geo={"fixes": [{"lat": north(20), "lng": OFF_LNG, "accuracy": 12}]}).open("punch")
    wait_ready(app)
    app.offline_api = True
    punch(app)
    assert app.page.evaluate("() => ocOutbox().length") == 0
    assert "Network error" in app.page.inner_text("#toast") or "internet" in app.page.inner_text("#toast").lower()


def test_deep_inside_with_wide_gps_error_can_punch(make_app):
    # Power cut, no Wi-Fi: the phone only manages ±65 m, but it is 15 m from the
    # office pin — the whole error circle is inside 100 m, so the punch is safe.
    app = make_app(email=LABOUR, geo={"fixes": [{"lat": north(15), "lng": OFF_LNG, "accuracy": 65}]}).open("punch")
    wait_ready(app)
    assert "inside" in app.page.inner_text("#geoText")
    punch(app)
    assert len(app.backend.punch_log) == 1 and app.backend.punch_log[0]["accuracy"] == 65


def test_wide_error_near_the_edge_is_still_refused(make_app):
    app = make_app(email=LABOUR, geo={"fixes": [{"lat": north(60), "lng": OFF_LNG, "accuracy": 65}]}).open("punch")
    app.page.wait_for_selector("#geoText:has-text('not yet precise enough')", timeout=10000)
    assert app.page.locator("#punchBtn").is_disabled()


def test_approximate_location_explains_precise_setting(make_app, monkeypatch):
    app = make_app(email=LABOUR, geo={"fixes": [{"lat": north(300), "lng": OFF_LNG, "accuracy": 1800}]})
    app.page.add_init_script("window.__fastCoarse = 1")
    app.open("punch")
    # jump the tracker clock past the 20 s threshold instead of waiting
    app.page.evaluate("() => { gpsTracker.startedAt -= 21000; gpsTracker._emit(); }")
    app.page.wait_for_selector("#gpsText:has-text('precise location')", timeout=5000)
    assert app.page.locator("#punchBtn").is_disabled()


def test_gps_warms_up_on_dashboard_and_survives_navigation(make_app):
    app = make_app(email=LABOUR, geo={"perm": "granted", "fixes": [{"lat": north(20), "lng": OFF_LNG, "accuracy": 14}]}).open()
    app.page.wait_for_function("() => typeof gpsTracker !== 'undefined' && gpsTracker && gpsTracker.state().best", timeout=8000)
    n0 = app.page.evaluate("() => gpsTracker.samples.length")
    assert n0 >= 1                                             # searched while on the dashboard
    app.go("leave")
    app.go("punch")
    # the same search continues: readings were kept, the button is ready at once
    app.page.wait_for_function("() => { const b=document.getElementById('punchBtn'); return b && !b.disabled; }", timeout=3000)
    assert app.page.evaluate("() => gpsTracker.samples.length") >= n0


def test_no_warm_up_without_permission(make_app):
    app = make_app(email=LABOUR, geo={"perm": "prompt", "fixes": [{"lat": north(20), "lng": OFF_LNG, "accuracy": 14}]}).open()
    app.page.wait_for_timeout(1500)
    assert app.page.evaluate("() => !gpsTracker")             # never asks for location on the dashboard
    assert app.page.evaluate("() => window.__geo.log.length") == 0


def test_live_punch_ignores_a_wrong_phone_clock(make_app):
    # phone clock is 1 hour behind; an ordinary (online) punch must use the server's time
    app = make_app(email=LABOUR, geo={"fixes": [{"lat": north(20), "lng": OFF_LNG, "accuracy": 12}]}).open("punch")
    wait_ready(app)
    app.page.evaluate("() => { const D = Date; window.__realNow = D.now; }")
    r = app.page.evaluate("""() => api('punch', {lat:%f, lng:%f, accuracy:12, clientId:'clk-1',
        clientTime: new Date(Date.now() - 3600e3).toISOString()})""" % (north(20), OFF_LNG))
    import datetime as dt
    from zoneinfo import ZoneInfo
    now = dt.datetime.now(ZoneInfo("Asia/Kolkata")).strftime("%H:%M")
    assert app.backend.punch_log[0]["time"] == now          # not one hour earlier


def test_full_phone_storage_never_fakes_a_saved_punch(make_app):
    app = make_app(email=LABOUR, geo={"fixes": [{"lat": north(20), "lng": OFF_LNG, "accuracy": 12}]}).open("punch")
    wait_ready(app)
    # make every write to storage fail, as on a phone with no space left
    app.page.evaluate("() => { Storage.prototype._set = Storage.prototype.setItem; Storage.prototype.setItem = function(){ throw new DOMException('full', 'QuotaExceededError'); }; }")
    app.offline_api = True
    punch(app)
    assert app.page.evaluate("() => { Storage.prototype.setItem = Storage.prototype._set; return ocOutbox().length; }") == 0
    assert "saved on this phone" not in app.page.inner_text("#toast")
    assert "waiting for signal" not in app.page.inner_text("#todayPunches")
