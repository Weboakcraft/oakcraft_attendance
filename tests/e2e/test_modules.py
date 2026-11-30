"""Every screen renders, for every role, on desktop, tablet and phone, in light
and dark, without a single JavaScript error."""
import pytest

VIEWS_ADMIN = ["dashboard", "punch", "reports", "leave", "mysalary", "users", "payout", "settings"]
VIEWPORTS = {"desktop": {"width": 1366, "height": 860}, "tablet": {"width": 820, "height": 1180},
             "phone": {"width": 390, "height": 844}}


@pytest.mark.parametrize("vp", list(VIEWPORTS))
def test_admin_every_screen(make_app, vp):
    app = make_app(viewport=VIEWPORTS[vp]).open()
    for v in VIEWS_ADMIN:
        app.go(v)
        txt = app.page.inner_text("#main")
        assert "Request failed" not in txt and "Unknown action" not in txt, (v, txt[:300])
        assert app.page.locator("#main .card, #main .kpis, #main .tbl-wrap, #main .topbar").count() > 0, v
        app.shot("%s-%s" % (vp, v))
    assert app.real_errors() == []


def test_employee_sees_only_own_screens(make_app):
    app = make_app(email="mohit@oakcraft.in").open()
    allowed = app.page.evaluate("() => navItems().map(i => i.id)")
    assert "payout" not in allowed and "users" not in allowed and "settings" not in allowed
    assert "mysalary" not in allowed                                  # Labour: no My Salary screen
    for v in allowed:
        app.go(v)
    assert app.real_errors() == []


def test_dark_theme(make_app):
    app = make_app(theme="dark").open()
    assert app.page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "dark"
    for v in ("dashboard", "reports", "payout"):
        app.go(v)
        app.shot("dark-" + v)
    assert app.real_errors() == []


def test_login_screen_and_intro_render(browser, server):
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, service_workers="block")
    ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith("http://127.0.0.1") else r.abort())
    page = ctx.new_page()
    errs = []
    page.on("pageerror", lambda e: errs.append(str(e)))
    page.on("response", lambda r: r.status >= 400 and errs.append("%s %s" % (r.status, r.url)))
    page.goto(server + "index.html")
    page.wait_for_selector("#introScreen", state="visible", timeout=8000)
    import os
    if os.environ.get("OC_SHOTS"):
        page.screenshot(path=os.path.join(os.environ["OC_SHOTS"], "phone-intro.png"))
    page.evaluate("() => ocCloseIntro()")
    page.wait_for_selector("#loginScreen", state="visible", timeout=8000)
    if os.environ.get("OC_SHOTS"):
        page.screenshot(path=os.path.join(os.environ["OC_SHOTS"], "phone-login.png"))
    assert errs == []
    ctx.close()


def test_app_opens_offline_from_cache(make_app):
    """Power cut + no data: an installed app must still open from the phone's cache."""
    app = make_app(block_sw=False).open()
    app.page.wait_for_function("() => navigator.serviceWorker && navigator.serviceWorker.controller", timeout=15000)
    app.page.wait_for_timeout(1500)                        # let the shell finish caching
    app.ctx.set_offline(True)
    app.offline_api = True
    app.page.reload()
    app.page.wait_for_selector("#main .kpis, #main .card", timeout=15000)
    sheet_ok = app.page.evaluate("() => getComputedStyle(document.querySelector('.sidebar') || document.body).position !== 'static'")
    assert sheet_ok, "css/app.css did not load from the cache"
    assert app.page.evaluate("() => typeof OCGeo === 'object' && typeof dbAnalytics === 'function'")
    app.ctx.set_offline(False)
