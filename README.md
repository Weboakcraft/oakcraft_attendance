# OakCraft Attendance

Punch in with a selfie and live location, leave, reports and payroll — one page,
one Google sign-in, works on any phone or laptop.

Live at **https://weboakcraft.github.io/oakcraft_attendance/**

| Path | What it is |
|---|---|
| `index.html` | The app's screens and logic — no build step |
| `css/app.css` | The professional blue theme (light + dark), one set of design tokens |
| `js/geo.js` | GPS engine — reliable office-location check without office Wi-Fi or power |
| `js/charts.js` | Dashboard trend chart and metric cards |
| `python/oc_attendance/` | Python engine: analytics, late / early / overtime rules, payroll checks, data validation, reports, nightly audit |
| `tests/` | Automatic tests: GPS engine (Node), Python engine, every screen in a real browser |
| `sw.js` | Service worker: caches the app so it opens without signal |
| `manifest.json`, `icon-*` | Makes it installable from the browser |
| `android/` | The Android app (a Trusted Web Activity) |
| `.well-known/assetlinks.json` | Proves the Android app owns this site — see below |
| `APPS_SCRIPT_PATCH.md` | Backend changes: offline punch, server-side 100 m check, Python audit |
| `.github/workflows/` | `tests.yml` runs all tests on every push · `nightly.yml` runs the Python audit · `android.yml` builds the APK |

Everything runs free: the app on GitHub Pages, the backend in Google Apps
Script with your Google Sheet, Python on GitHub Actions.

The backend is a Google Apps Script talking to a Google Sheet. Its address and
OAuth client id are in `CONFIG` at the top of the `<script>` block in `index.html`.

---

## The Android app

It is a **Trusted Web Activity**, not a WebView wrapper. That is not a style
choice: Google refuses to sign anyone in inside an embedded WebView
(`disallowed_useragent`), and both sign-in paths in this app go through Google.
A TWA runs the same site in Chrome's engine with **no address bar**, so sign-in,
the selfie camera, GPS, CSV downloads and payslip printing all behave exactly as
they do in the browser.

Build it from **Actions → Build Android APK → Run workflow**. It needs the same
four signing secrets as the stock app — `KEYSTORE_BASE64`, `KEYSTORE_PASSWORD`,
`KEY_ALIAS`, `KEY_PASSWORD`.

### The one thing that has to be right

Android checks that the app is allowed to own the site by fetching

```
https://weboakcraft.github.io/.well-known/assetlinks.json
```

— from the **domain root**, never from a sub-path. A GitHub Pages project site
lives under `/oakcraft_attendance/`, so the copy in this repository is *not* the
one Android reads. Publish a repository named `weboakcraft.github.io` containing
that same `.well-known/assetlinks.json` and the check passes.

Until it does, the app still works — it just opens in a Chrome tab with a visible
address bar instead of looking like a native app.

---

## Version 2 — what changed

**Location during power cuts.** GPS on the phone never needed the office's
power — but indoors the phone locates itself mostly from Wi-Fi, so when the
office Wi-Fi goes down with the power, the first satellite fix can take up to a
minute and early readings are poor. `js/geo.js` therefore:
- starts searching as soon as the app opens (only if location permission was
  already given, and only while today still needs a punch) and keeps the search
  running across screens, so the Punch screen is usually ready at once;
- keeps a satellite watch running, restarts it after timeouts, and judges the
  single most accurate reading of the last 30 s;
- accepts a reading that *proves* the person is inside: ±50 m, or — with a
  wider error — when the whole error circle is inside the zone
  (distance + error ≤ radius). This is never looser than before;
- explains blocked permission, Location switched off, no satellites, and phones
  giving only an "approximate location" (how to switch on precise location).

**The rules:** reading ≤ 30 s old, inside the office radius capped at 100 m,
accurate enough to prove it. Nobody outside 100 m can punch.

**No internet.** A punch whose request fails (dead office router, no data) is
kept on the phone with the time it was taken and sent automatically later,
de-duplicated by `clientId` — once the backend has part A of
`APPS_SCRIPT_PATCH.md`. Until then a punch still needs a connection, so time is
never recorded wrongly.

**Design.** A professional blue theme across every screen, light and dark; the
styles moved to `css/app.css`.

**Dashboard.** Enterprise metric cards (gradient icons, progress rings,
interactive sparklines, % change and previous-period values). The Analytics
section — cards, team heatmap and the other charts — shows the current
calendar month by default, or any custom date range (up to 62 days). Every
figure comes from the attendance rows; nothing is estimated.

**Access.** My Salary is shown to Staff (and to HR / Admin on the payroll);
Labour and Workers don't get the screen — no salary data is deleted, and HR
still sees every payslip under Payout. Server-side rule: APPS_SCRIPT_PATCH.md D.

**Speed.** Measured on the live backend, Apps Script takes 2–4 s a call and
this month's report ~9 s. The app now keeps answers fresh for 1–10 minutes
(5 for the month report, 90 s on Reports / Payout), refreshes only when the
25 s change check says the Sheet changed, never re-downloads the heavy report
just because someone punched, lets saves (punch, leave, approvals) skip the
request queue, loads the dashboard's two periods in parallel, and drops
blur effects on phones. Server-side caching of the month report:
APPS_SCRIPT_PATCH.md E.

**Python.** `python -m oc_attendance` — `check` (data problems), `report` (CSV /
Excel, formula-injection safe) and `nightly` (GitHub Actions). Its statistics,
time parsing, distance and rupees-in-words are tested to match the app's
JavaScript exactly.

**Tests.** `node --test tests/js/*.test.js`, `pytest tests/python`,
`pytest tests/e2e` — the e2e suite drives every screen for each role on phone,
tablet and desktop against a fake backend, plus power-cut, no-Wi-Fi, no-internet,
permission-off, inside-100 m and outside-100 m punch scenarios.

## Earlier fixes

* **Payout and Settings were unreachable on a phone.** The bottom bar showed only
  the first five screens; Admin has seven. There is now a *More* button.
* **The punch screen showed stale state.** After punching in it still said
  "Punch In", because the refresh was served from the offline cache.
* **Writes were retried three times.** A punch that timed out on the way back had
  already been recorded, so the retry created a duplicate. Only reads retry now.
* **Offline outbox.** A leave application made with no signal is saved and sent
  automatically. Punching offline stays blocked until the backend honours the
  time the phone recorded — see `APPS_SCRIPT_PATCH.md`.
* **Every failure said "Network error".** An Apps Script crash now says so.
* **CSV exports** could be broken by a comma in any field, and a name beginning
  with `=` ran as a formula when the file was opened.
* **Quotes in data broke inline click handlers** — a holiday or employee name
  containing `'` could break out of the JavaScript string.
* **Touch.** Chart and calendar tooltips only ever responded to a mouse; the
  approve/reject buttons were 28 px and unlabelled; muted text failed contrast.
* **Camera.** A selfie survived a screen change invisibly, *Retake* could strand
  you with no camera, and a too-early snap produced a broken image.
* **Service worker updates** apply by themselves: `sw.js` calls `skipWaiting()`,
  so a new build activates at once and the page reloads onto it. There is no
  "update available" banner, because there is never a waiting worker for one to
  offer. A full cache no longer wipes every screen's offline copy.
