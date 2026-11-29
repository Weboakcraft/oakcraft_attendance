"""Leave screen: six columns, remarks and actions only inside View Details,
approval workflow unchanged."""

COLS = ["Employee Name", "Leave Type", "Start Date", "End Date", "Total Days", "Status"]


def _open(app):
    app.go("leave")
    app.page.wait_for_selector("#lvTable table", timeout=10000)
    return app


def test_main_table_has_six_columns_and_no_remarks_or_actions(make_app):
    app = _open(make_app().open())
    heads = [h.strip() for h in app.page.locator("#lvTable thead th").all_text_contents()]
    assert heads[:6] == COLS and len([h for h in heads if h and h != "Details"]) == 6
    table = app.page.inner_text("#lvTable")
    assert "family function" not in table.lower()                    # remarks are not in the table
    assert app.page.locator("#lvTable .btn-good, #lvTable .btn-danger").count() == 0
    assert app.page.locator("#lvTable .lr-view").count() == len(app.backend.leaves)
    app.shot("leave-table")
    assert app.real_errors() == []


def test_view_details_shows_remarks_and_approves(make_app):
    app = _open(make_app().open())
    lv = next(l for l in app.backend.leaves if l["id"] == "LV1")
    row = app.page.locator("#lvTable tbody tr", has_text=lv["name"]).first
    row.locator(".lr-view").click()
    app.page.wait_for_selector(".lr-drawer-bg.open .lr-drawer", timeout=5000)
    app.page.wait_for_timeout(350)
    panel = app.page.inner_text(".lr-drawer")
    assert lv["remarks"] in panel and "Approve" in panel and "Reject" in panel
    app.shot("leave-details")
    app.page.click(".lr-drawer .btn-good")
    app.page.wait_for_function("() => !document.querySelector('.lr-drawer-bg.open')", timeout=8000)
    assert lv["status"] == "Approved"                                  # same decideLeave workflow
    app.page.wait_for_selector("#lvTable table")
    assert "Approved" in app.page.locator("#lvTable tbody tr", has_text=lv["name"]).first.inner_text()


def test_reject_and_already_decided(make_app):
    app = _open(make_app().open())
    app.page.locator("#lvTable tbody tr", has_text="Mohit Verma").first.locator(".lr-view").click()
    app.page.wait_for_selector(".lr-drawer-bg.open")
    app.page.click(".lr-drawer .btn-danger")
    app.page.wait_for_function("() => !document.querySelector('.lr-drawer-bg.open')", timeout=8000)
    assert next(l for l in app.backend.leaves if l["id"] == "LV4")["status"] == "Rejected"
    # a decided request shows who decided and has no approve / reject buttons
    app.page.wait_for_selector("#lvTable table")
    app.page.locator("#lvTable tbody tr", has_text="Sunil Kumar").first.click()
    app.page.wait_for_selector(".lr-drawer-bg.open")
    assert app.page.locator(".lr-drawer .btn-good").count() == 0
    assert "riya@oakcraft.in" in app.page.inner_text(".lr-drawer")
    app.page.keyboard.press("Escape")
    app.page.wait_for_function("() => !document.querySelector('.lr-drawer-bg.open')", timeout=3000)


def test_filters_and_search(make_app):
    app = _open(make_app().open())
    app.page.evaluate("() => lvSet('f','pending')")
    assert app.page.locator("#lvTable tbody tr").count() == sum(l["status"] == "Pending" for l in app.backend.leaves)
    app.page.evaluate("() => lvSet('f','all')")
    app.page.fill(".lr-search input", "imran")
    assert app.page.locator("#lvTable tbody tr").count() == 1


def test_employee_sees_own_leave_without_actions(make_app):
    app = _open(make_app(email="mohit@oakcraft.in").open())
    assert app.page.locator("#lvTable tbody tr").count() == 1
    app.page.locator("#lvTable .lr-view").first.click()
    app.page.wait_for_selector(".lr-drawer-bg.open")
    assert app.page.locator(".lr-drawer .btn-good, .lr-drawer .btn-danger").count() == 0
    assert "No remarks" in app.page.inner_text(".lr-drawer")


def test_apply_leave_still_works(make_app):
    app = _open(make_app(email="mohit@oakcraft.in").open())
    app.page.click("text=+ Apply Leave")
    app.page.fill("#lvRem", "Doctor appointment")
    app.page.click(".modal .btn-p")
    app.page.wait_for_selector("#lvTable table")
    app.page.wait_for_timeout(300)
    assert any(l["remarks"] == "Doctor appointment" for l in app.backend.leaves)
    assert app.page.locator("#lvTable tbody tr").count() == 2


def test_leave_on_phone(make_app):
    app = _open(make_app(viewport={"width": 390, "height": 844}).open())
    app.shot("phone-leave")
    app.page.locator("#lvTable .lr-view").first.click()
    app.page.wait_for_selector(".lr-drawer-bg.open")
    app.page.wait_for_timeout(350)
    app.shot("phone-leave-details")
    assert app.page.evaluate("() => document.documentElement.scrollWidth - innerWidth") <= 1
