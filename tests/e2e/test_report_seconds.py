"""Reports: Punch In / Punch Out as 09:38:21 AM and Hours as 08:21:47 (Punch Out - Punch In)."""
import re


def test_reports_show_seconds(make_app):
    app = make_app().open()
    app.go("reports")
    app.page.wait_for_selector("#repTable tbody tr")
    rows = app.page.evaluate("""() => [...document.querySelectorAll('#repTable tbody tr')].map(tr =>
        [...tr.children].slice(3, 6).map(td => td.innerText.trim()))""")
    done = [r for r in rows if r[1] != '—']
    assert done, rows[:5]
    for pin, pout, hrs in done:
        assert re.fullmatch(r"\d{2}:\d{2}:\d{2} [AP]M", pin), pin
        assert re.fullmatch(r"\d{2}:\d{2}:\d{2} [AP]M", pout), pout
        assert re.fullmatch(r"\d{2}:\d{2}:\d{2}", hrs), hrs
    # the shown hours equal Punch Out - Punch In
    def secs(t):
        h, m, s = map(int, t[:8].split(':'))
        if t.endswith('PM') and h < 12: h += 12
        if t.endswith('AM') and h == 12: h = 0
        return h * 3600 + m * 60 + s
    pin, pout, hrs = done[0]
    h, m, s = map(int, hrs.split(':'))
    assert (secs(pout) - secs(pin)) % 86400 == h * 3600 + m * 60 + s
    app.shot("reports-seconds")
    assert app.real_errors() == []
