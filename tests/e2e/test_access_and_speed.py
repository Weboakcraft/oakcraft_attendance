"""My Salary visibility per employee type, and the speed layer (caching,
no repeated requests, saves never stale)."""
import pytest

STAFF, LABOUR, WORKER, HR_STAFF, ADMIN = ("pooja@oakcraft.in", "mohit@oakcraft.in", "imran@oakcraft.in",
                                          "riya@oakcraft.in", "mis@oakcraft.in")


# ------------------------------------------------------------------ My Salary
@pytest.mark.parametrize("email,expect", [(STAFF, True), (LABOUR, False), (WORKER, False)])
def test_my_salary_menu_by_type(make_app, email, expect):
    app = make_app(email=email).open()
    nav = app.page.evaluate("() => navItems().map(i => i.id)")
    assert ("mysalary" in nav) is expect
    side = app.page.inner_text("#sideNav")
    assert ("My Salary" in side) is expect
    assert app.real_errors() == []


@pytest.mark.parametrize("email", [LABOUR, WORKER])
def test_labour_and_worker_cannot_open_my_salary(make_app, email):
    app = make_app(email=email).open()
    app.page.evaluate("() => go('mysalary')")                      # typed address / old link / shortcut
    app.page.wait_for_timeout(600)
    assert app.page.evaluate("() => S.view") != "mysalary"
    assert "payslip" not in app.page.inner_text("#main").lower()
    # nothing salary-related was fetched or kept on the phone
    assert "getMyPayout" not in app.backend.calls
    assert app.page.evaluate("() => Object.keys(localStorage).filter(k => k.startsWith('occ:getMyPayout')).length") == 0
    # the bottom bar on a phone does not offer it either
    assert app.page.evaluate("() => [...document.querySelectorAll('#bottomNav [data-v], .bottom-nav [data-v]')].some(b => b.dataset.v === 'mysalary')") is False


def test_old_salary_copy_is_removed_from_a_labour_phone(make_app):
    app = make_app(email=LABOUR)
    app.ctx.add_init_script("localStorage.setItem('occ:getMyPayout:{\"month\":\"2026-11\"}', JSON.stringify({t:Date.now(), d:{row:{net:1}}}))")
    app.open()
    assert app.page.evaluate("() => Object.keys(localStorage).filter(k => k.startsWith('occ:getMyPayout')).length") == 0


def test_staff_and_hr_keep_my_salary(make_app):
    # with the live backend's payroll flag: Staff on payroll and HR on payroll see it
    for email in (STAFF, HR_STAFF):
        app = make_app(email=email)
        app.backend.payroll = {STAFF, HR_STAFF, LABOUR}
        app.open()
        app.go("mysalary")
        assert app.page.evaluate("() => S.view") == "mysalary", email
        assert app.real_errors() == []


def test_hr_account_of_type_labour_keeps_my_salary(make_app):
    app = make_app(email=HR_STAFF)
    app.backend.payroll = {HR_STAFF}
    app.backend.type_override = {HR_STAFF: "Labour"}
    app.open()
    assert "mysalary" in app.page.evaluate("() => navItems().map(i => i.id)")


def test_labour_on_payroll_still_has_no_my_salary(make_app):
    app = make_app(email=LABOUR)
    app.backend.payroll = {LABOUR}                                 # paid a salary, but Labour
    app.open()
    assert "mysalary" not in app.page.evaluate("() => navItems().map(i => i.id)")


def test_management_without_payroll_flag_unchanged(make_app):
    app = make_app(email=ADMIN)
    app.backend.payroll = set()                                    # not on the payroll
    app.open()
    assert "mysalary" not in app.page.evaluate("() => navItems().map(i => i.id)")


def test_salary_data_untouched_for_hr(make_app):
    # HR still sees every employee's payout — including Labour and Workers
    app = make_app(email=ADMIN).open()
    app.go("payout")
    txt = app.page.inner_text("#main")
    assert "Mohit Verma" in txt and "Imran Khan" in txt


# ---------------------------------------------------------------- speed layer
def _calls(app):
    return len(app.backend.calls)


def test_moving_between_screens_does_not_refetch(make_app):
    app = make_app(email=ADMIN).open()
    app.page.wait_for_selector("#dbAna .kpis", timeout=15000)
    app.page.wait_for_timeout(2500)                                # start-up + background preload done
    n = _calls(app)
    for v in ("reports", "leave", "dashboard", "reports", "dashboard", "users"):
        app.go(v)
    app.page.wait_for_timeout(800)
    new = [c for c in app.backend.calls[n:] if c != "ping"]
    assert new == [], new                                          # everything came from the fresh cache
    assert app.real_errors() == []


def test_own_save_is_shown_immediately(make_app):
    app = make_app(email=ADMIN).open()
    app.go("leave")
    app.page.locator("#lvTable tbody tr", has_text="Neha Singh").first.locator(".lr-view").click()
    app.page.wait_for_selector(".lr-drawer-bg.open")
    app.page.click(".lr-drawer .btn-good")
    app.page.wait_for_function("() => !document.querySelector('.lr-drawer-bg.open')", timeout=8000)
    app.page.wait_for_selector("#lvTable table")
    app.page.wait_for_timeout(400)
    # the list was fetched again after the save — not served from the 90 s cache
    assert "Approved" in app.page.locator("#lvTable tbody tr", has_text="Neha Singh").first.inner_text()


def test_change_elsewhere_refreshes_light_data_not_the_heavy_report(make_app):
    app = make_app(email=ADMIN).open()
    app.page.wait_for_selector("#dbAna .kpis", timeout=15000)
    app.page.wait_for_timeout(5000)                                # first background check has run
    n = _calls(app)
    app.backend.version += 1                                       # someone punched somewhere else
    app.page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
    app.page.wait_for_timeout(1500)
    new = app.backend.calls[n:]
    assert "getDashboard" in new                                   # the live part refreshed
    assert "getReports" not in new                                 # the ~9 s month report did not


def test_reports_screen_refreshes_its_report_on_change(make_app):
    app = make_app(email=ADMIN).open()
    app.go("reports")
    app.page.wait_for_timeout(5000)
    n = _calls(app)
    app.backend.version += 1
    app.page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")
    app.page.wait_for_timeout(1500)
    assert "getReports" in app.backend.calls[n:]


def test_punch_is_not_queued_behind_slow_reads(make_app):
    # two slow (~3 s) reads fill both request slots; the punch must not wait for them
    app = make_app(email=LABOUR, geo={"fixes": [{"lat": 28.7399, "lng": 77.0547, "accuracy": 12}]})
    app.ctx.add_init_script("""(function(){ var of = window.fetch;
      window.fetch = function(u, o){ var p = of.apply(this, arguments);
        var slow = o && o.body && /"getHolidays"|"getUsers"/.test(o.body);
        return slow ? p.then(function(r){ return new Promise(function(res){ setTimeout(function(){ res(r); }, 3000); }); }) : p; };
    })();""")
    app.open("punch")
    app.page.wait_for_function("() => { const b=document.getElementById('punchBtn'); return b && !b.disabled; }", timeout=10000)
    app.page.evaluate("() => { api('getHolidays', {}, {fresh:true}); api('getUsers', {}, {fresh:true}); }")
    app.page.wait_for_timeout(100)
    t = app.page.evaluate("""async () => { const a = performance.now();
        await api('punch', {lat:28.7399, lng:77.0547, accuracy:12, clientId:'speed-1'}); return performance.now() - a; }""")
    assert t < 1500, t
    assert len(app.backend.punch_log) == 1
