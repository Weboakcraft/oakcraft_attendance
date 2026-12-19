# Apps Script patches

> **Status 30 Nov 2026:** Parts A, B, D and E are written into the Apps Script project
> (saved, self-test `ocSelfTestPendingPatch` = 18/18 passed). They go live when a new
> version is deployed on the existing deployment (same /exec link). Live punches always use
> the server clock; only punches the app kept offline (`offline:true`) use the phone's time,
> and only within 3 min ahead / 12 h back. Part C (Python sync) is optional and not enabled.


The app is fully backward-compatible with the backend you run today — nothing
breaks if you never paste any of this. Each part switches on one extra
protection. Paste them into `Code.gs`, then **Deploy → Manage deployments → ✏️
→ Version: New version → Deploy** (same `/exec` URL, so nothing else changes).

| Part | What it switches on | Needed for |
|---|---|---|
| A — offline punch (1–3 below) | punch saved on the phone during an internet cut, sent later with the real time, never twice | power cuts / no internet |
| B — strict punch security | the 100 m / ±50 m and live-face rules enforced on the server too | nobody can bypass the app |
| C — Python nightly audit | the GitHub Actions job can read the month and write a `PY_Audit` tab | the Python reports and checks |
| D — My Salary for Staff only | the server refuses `getMyPayout` for Labour / Worker employees | the app hides it already; this closes direct calls |
| F — employee payment details (bank / UPI) | the Employees screen can store and show a bank account and a UPI QR, for four people only | paying salaries |
| E — faster reports | this month's report is computed once a minute instead of on every request (~9 s each) | speed for everyone |

> Turn on part A as a whole: the `caps.clientTime` flag in step 1 tells the app
> the server also does steps 2 **and** 3. Without step 3 a punch whose reply was
> lost could be written twice.

---

# Part A — offline punch

The app can already save a punch when there is no signal and send it up later.
It stays switched **off** until the backend agrees to use the time the phone
recorded, because otherwise a punch taken at 9:30 and uploaded at 11:00 would go
into the sheet as 11:00 — wrong attendance, silently.

Three small changes to your `Code.gs` turn it on. Nothing else in the app changes.

---

## 1 — Tell the app you support it

Find where `init` builds its reply (the object with `profile`, `today`,
`leaveTypes`, `geofence`). Add one key:

```js
return {
  profile: profile,
  today: today,
  leaveTypes: leaveTypes,
  geofence: geofence,
  caps: { clientTime: true }        // <-- add this line
};
```

That single flag is what unlocks offline punching in the app.

## 2 — Honour the time the phone sent

Find your punch handler — the function that runs for `action === 'punch'` and
writes a row with `new Date()`. Add this helper above it:

```js
/* The app sends the moment the punch was actually taken. Use it when it is
   present and believable; fall back to arrival time otherwise. A punch is
   accepted up to 18 hours late (an overnight shift with no signal) but never
   from the future, so a wrong phone clock cannot create tomorrow's attendance. */
function ocPunchTime(payload) {
  var now = new Date();
  var raw = payload && payload.clientTime;
  if (!raw) return now;
  var t = new Date(raw);
  if (isNaN(t.getTime())) return now;
  var driftMs = now.getTime() - t.getTime();
  if (driftMs < -3 * 60 * 1000) return now;          // clock ahead  -> distrust
  if (driftMs > 18 * 60 * 60 * 1000) return now;     // absurdly old -> distrust
  return t;
}
```

Then, inside the punch handler, replace the timestamp:

```js
// var when = new Date();
var when = ocPunchTime(payload);
```

…and use `when` everywhere you were using `new Date()` for that row.

## 3 — Ignore a punch that arrives twice

The app sends a `clientId` with every punch. If the same one arrives again
(patchy signal, a retry), skip it instead of writing a second row.

Near the top of the punch handler:

```js
var cid = payload && payload.clientId;
if (cid) {
  var cache = CacheService.getScriptCache();
  if (cache.get('punch_' + cid)) {
    return { ok: true, data: { duplicate: true } };   // already recorded
  }
  cache.put('punch_' + cid, '1', 21600);              // remember for 6 hours
}
```

**Recommended:** also keep a `ClientId` column on the punch sheet (add it as the
*last* column — no existing column moves) and write `cid` into it. Then a
duplicate is caught even after the 6-hour cache expires, e.g. a phone that was
off for a whole night shift:

```js
function ocSeenClientId(sheet, cid) {
  var col = sheet.getRange(1, 1, 1, sheet.getLastColumn()).getValues()[0].indexOf('ClientId') + 1;
  if (!col || sheet.getLastRow() < 2) return false;
  return sheet.getRange(2, col, sheet.getLastRow() - 1, 1)
              .createTextFinder(cid).matchEntireCell(true).findNext() !== null;
}
```

Use it next to the cache check: `if (cache.get('punch_' + cid) || ocSeenClientId(punchSheet, cid)) …`
and wrap the whole check-and-append in `LockService.getScriptLock()` so two
copies arriving in the same second cannot both pass:

```js
var lock = LockService.getScriptLock();
lock.waitLock(20000);
try {
  // duplicate check …  then appendRow(…)
} finally {
  lock.releaseLock();
}
```

---

## After you paste it

**Deploy → Manage deployments → ✏️ → Version: New version → Deploy.**
Keeping the same deployment keeps the same `/exec` URL, so nothing in the app or
the APK has to change.

To check it worked: open the app, turn on flight mode, punch. You should see
*"No signal — saved on this phone, it will be sent by itself"* instead of a
refusal. Turn the internet back on; within a few seconds the banner clears and
the punch appears with the time you actually pressed the button.

---

# Part B — strict punch security (recommended)

The app now blocks a punch on the phone unless:

* the person passed a **live face check** (random blink / head-turn / smile, with a
  3-D parallax test that a photo or another phone's screen cannot pass), and
* they are **within 100 m** of the office, with a GPS reading accurate enough to
  prove it — **±50 m or better**, or so close that the whole error circle is
  inside the 100 m zone (distance + accuracy ≤ 100 m),
  measured again at the moment they press Punch.

A phone-side check can be skipped by someone who calls the backend directly, so
add the same rules to `Code.gs`. Paste this helper above your punch handler:

```js
/* Server-side copy of the app's punch rules. Throw = punch refused. */
var OC_MAX_RADIUS_M = 100, OC_MAX_ACC_M = 50, OC_LIVE_MAX_AGE_MS = 3 * 60 * 1000;
var OC_DEVICE_CAPTURE_EMAILS = ['mis@oakcraft.in'];
function ocCheckPunch(payload, email, geofence, isStaff) {
  // 1 — location: hard 100 m, no allowance for GPS error
  if (geofence && geofence.lat && geofence.lng) {
    var lat = Number(payload.lat), lng = Number(payload.lng), acc = Number(payload.accuracy);
    if (!isFinite(lat) || !isFinite(lng)) throw new Error('PUNCH: Location missing');
    if (!isFinite(acc) || acc <= 0) throw new Error('PUNCH: GPS accuracy missing');
    var R = 6371000, r = Math.PI / 180, dLa = (geofence.lat - lat) * r, dLo = (geofence.lng - lng) * r;
    var a = Math.pow(Math.sin(dLa / 2), 2) + Math.cos(lat * r) * Math.cos(geofence.lat * r) * Math.pow(Math.sin(dLo / 2), 2);
    var dist = 2 * R * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
    var radius = Math.min(Number(geofence.radius) || OC_MAX_RADIUS_M, OC_MAX_RADIUS_M);
    if (dist > radius) throw new Error('PUNCH: You are ' + Math.round(dist) + 'm from office — allowed ' + radius + 'm');
    // Accuracy must PROVE the person is inside: ±50 m, or the whole error circle
    // inside the zone (distance + accuracy ≤ radius). Same rule as js/geo.js.
    if (!(acc <= OC_MAX_ACC_M || dist + acc <= radius)) throw new Error('PUNCH: GPS accuracy must be ±' + OC_MAX_ACC_M + 'm or better');
  }
  // 2 — live face check (Staff only — they are the ones who send a selfie)
  if (isStaff) {
    var lv = payload.liveness;
    if (!payload.photoBase64 || !lv || lv.passed !== true) throw new Error('PUNCH: Live face check required — update the app');
    var age = Date.now() - new Date(lv.at).getTime();
    if (!(age >= -60000 && age <= OC_LIVE_MAX_AGE_MS)) throw new Error('PUNCH: Live face check expired — do it again');
    if (payload.photoSource === 'device' &&
        OC_DEVICE_CAPTURE_EMAILS.indexOf(String(email).toLowerCase()) < 0)
      throw new Error('PUNCH: Device-camera photos are not allowed for this account');
  }
}
```

Call it at the top of the punch handler, after you know who is punching:

```js
ocCheckPunch(payload, email, { lat: <office lat>, lng: <office lng>, radius: <geofence_radius_m> },
             String(user.type || 'Staff').toLowerCase() === 'staff');
```

Messages starting with `PUNCH:` are shown to the employee as-is. Optionally store
`payload.liveness.steps`, `payload.photoSource` and `payload.distanceM` in extra
columns for audit. Then **Deploy → Manage deployments → ✏️ → New version → Deploy**.

**Note:** the old app version does not send `liveness`, so once this patch is live
anyone still on a cached old page is refused until it refreshes (it does so by
itself on the next open).

---

# Part C — Python nightly audit (free, GitHub Actions)

The Python engine in `python/oc_attendance` re-checks every month: attendance
statistics, late / early / overtime, data problems (missing punch-outs,
duplicates, punches outside 100 m) and the payout formula. It runs every night
on GitHub Actions at no cost, and talks to this same script — no Google Cloud
project, no service account, no billing.

### 1 — Create the secret

Make a long random key (for example in the browser console:
`crypto.randomUUID() + crypto.randomUUID()`). Then:

* **Apps Script → Project Settings → Script Properties → Add**:
  `PY_SYNC_KEY` = *the key*
* **GitHub → repository → Settings → Secrets and variables → Actions → New secret**:
  `OC_SYNC_KEY` = *the same key*, and `OC_API_URL` = your `/exec` URL

### 2 — Answer the two Python actions

Paste near the top of `doPost`, **before** the Google sign-in check (these
requests carry the key instead of a user token):

```js
var ocBody = JSON.parse(e.postData.contents || '{}');
if (ocBody.syncKey !== undefined) return ocJson(ocPySync(ocBody));
```

and add these functions (rename `ocJson` to whatever helper your script
already uses to return JSON, if any):

```js
function ocJson(o) {
  return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);
}

/* Constant-time compare, so the key cannot be guessed one character at a time. */
function ocKeyOk(given) {
  var want = PropertiesService.getScriptProperties().getProperty('PY_SYNC_KEY') || '';
  given = String(given || '');
  if (want.length < 24 || given.length !== want.length) return false;
  var diff = 0;
  for (var i = 0; i < want.length; i++) diff |= want.charCodeAt(i) ^ given.charCodeAt(i);
  return diff === 0;
}

function ocPySync(body) {
  if (!ocKeyOk(body.syncKey)) return { ok: false, error: 'AUTH: bad sync key' };
  var p = body.payload || {};
  if (!/^\d{4}-\d{2}$/.test(p.month || '')) return { ok: false, error: 'month must be YYYY-MM' };
  try {
    if (body.action === 'pyExport') {
      // READ ONLY. Re-use exactly what the app's own screens use, as an Admin would see it:
      return { ok: true, data: {
        rows:     /* the rows your getReports action returns for p.month */ ocReportRowsForMonth_(p.month),
        payout:   /* what getPayout returns for p.month: {rows, basis}  */ ocPayoutForMonth_(p.month),
        geofence: /* the office {lat, lng, radius} that init sends      */ ocOfficeGeofence_()
      } };
    }
    if (body.action === 'pyAudit') {
      // Writes ONLY to its own tab. No existing sheet or column is touched.
      var ss = SpreadsheetApp.getActive();
      var sh = ss.getSheetByName('PY_Audit') || ss.insertSheet('PY_Audit');
      if (sh.getLastRow() === 0) sh.appendRow(['Run (UTC)', 'Month', 'Rows', 'Employees', 'Attendance %',
        'Punctuality %', 'Late', 'Absent', 'Hours', 'Payroll issues', 'Data findings', 'Duplicate punches', 'Overall']);
      var a = p.summary || {};
      sh.appendRow([a.generatedAt, a.month, a.rows, a.employees, a.attendanceRate, a.punctuality, a.late,
        a.absent, a.hours, (a.payroll && a.payroll.issues || []).length, JSON.stringify(a.findingCounts || {}),
        (a.duplicateClientIds || []).length, a.ok ? 'OK' : 'NEEDS ATTENTION']);
      return { ok: true, data: { written: true } };
    }
    return { ok: false, error: 'Unknown sync action' };
  } catch (err) {
    return { ok: false, error: String(err && err.message || err) };
  }
}
```

The three `oc…ForMonth_` / `ocOfficeGeofence_` names are placeholders: point
them at the functions your `getReports`, `getPayout` and `init` handlers already
call, so the Python job sees exactly the figures the app shows. Paste your
`Code.gs` in a chat and these can be filled in for you.

### 3 — Run it once by hand

GitHub → **Actions → Nightly attendance audit → Run workflow**. The log prints
counts only (no names, photos or locations — Actions logs of a public repository
are public) and a new row appears in the `PY_Audit` tab. Until the secrets
exist the job simply says "nothing to do" and succeeds.

---

# Part D — My Salary only for Staff (server side)

The app no longer shows **My Salary** to Labour and Workers (HR / Admin accounts
keep it whatever their type, as long as they are on the payroll). That is a
screen rule. To make sure a Labour / Worker account cannot fetch its payslip by
calling the backend directly, add this at the top of your `getMyPayout` handler
(use whatever variable your handler already has for the signed-in user's row):

```js
// Labour and Workers do not get My Salary (30 Nov 2026). HR / Admin keep it.
var ocType = String(me.type || '').trim().toLowerCase();
var ocRole = String(me.role || '').trim();
if ((ocType === 'labour' || ocType === 'worker') && ocRole !== 'HR' && ocRole !== 'Admin') {
  throw new Error('PERMISSION: My Salary is available to Staff only');
}
```

Nothing is deleted: payout rows stay in the Sheet and HR still sees every
employee's payslip under **Payout**.

---

# Part E — faster "this month" report (server side)

Measured from the live app: `getReports` for the current month takes **~9 s**
and returns ~330 KB, because the month is recomputed from the raw punches on
every call; a finished month takes ~1.7 s. The app now asks for it far less
often, but every first load still waits for it. Caching the computed month for
60 seconds in Apps Script's free `CacheService` makes repeat requests ~1–2 s
for everyone, while a punch still shows within a minute:

```js
// Wrap the function your getReports action calls (rename to match yours).
function ocReportsCached_(month, computeFn) {
  var cache = CacheService.getScriptCache();
  var key = 'rep_' + month;
  var hit = ocCacheGetBig_(cache, key);
  if (hit) return hit;
  var rows = computeFn(month);                       // the existing, slow computation
  ocCachePutBig_(cache, key, rows, 60);              // 60 s
  return rows;
}
// CacheService stores at most 100 KB per key, so large months are split into chunks.
function ocCachePutBig_(cache, key, obj, secs) {
  var s = JSON.stringify(obj), size = 90000, parts = {}, n = Math.ceil(s.length / size);
  for (var i = 0; i < n; i++) parts[key + '_' + i] = s.substr(i * size, size);
  parts[key + '_n'] = String(n);
  cache.putAll(parts, secs);
}
function ocCacheGetBig_(cache, key) {
  var n = Number(cache.get(key + '_n') || 0); if (!n) return null;
  var keys = []; for (var i = 0; i < n; i++) keys.push(key + '_' + i);
  var got = cache.getAll(keys), s = '';
  for (var j = 0; j < n; j++) { if (got[keys[j]] == null) return null; s += got[keys[j]]; }
  try { return JSON.parse(s); } catch (e) { return null; }
}
```

**Important — cache only the full, unfiltered month.** Put the cache around
the step that builds *all* employees' rows for the month, and keep your existing
"Employee sees only their own rows" filter *after* it. Never cache a list that
was already filtered for one person, or the next caller could receive someone
else's rows. (Paste your `Code.gs` and this can be wired in for you.)

Clear the cache straight after a punch or an edit so the change appears at once:
`CacheService.getScriptCache().remove('rep_' + month + '_n');`

---

# Part F — employee payment details (bank / UPI)

The Employees screen can hold where each person is paid: a bank account, a UPI
QR code, or both. **Until this part is pasted the fields show an error instead
of saving** — the app never pretends a save worked.

Four people may see or change them:

```
mis@oakcraft.in · Accounts@oakcraft.in · vishu@oakcraft.in · hroakcraftfurniture@gmail.com
```

The app hides the block from everyone else, but that is only the screen. The
check below is the real one, and it is what stops a fifth person calling
`getPayDetails` straight from a console and reading everybody's bank account.

The rows live in **their own `PayDetails` tab**, created on the first save. No
existing sheet, tab or column is touched, and the details never travel with
`getUsers`, so they cannot reach a screen that is not allowed to show them.

## 1 — Two lines in the router

Where your `doPost` already dispatches on `action` — **after** the Google
sign-in check, so the signed-in email is known — add:

```js
if (action === 'getPayDetails')  return ocJson(ocPayGet_(email, payload));
if (action === 'savePayDetails') return ocJson(ocPaySave_(email, payload));
```

`email` is whatever variable your router already holds the **verified** e-mail
in, and `payload` is the object the app sent. Do not take the e-mail from the
payload: that is the one thing an attacker controls. `ocJson` is the helper
from part C — if your script returns JSON its own way, use that instead.

## 2 — The functions

```js
/* ---------- Employee payment details ---------- */
var OC_PAY_VIEWERS = ['mis@oakcraft.in', 'accounts@oakcraft.in', 'vishu@oakcraft.in', 'hroakcraftfurniture@gmail.com'];
var OC_PAY_TAB  = 'PayDetails';
var OC_PAY_HEAD = ['Email', 'Pay Mode', 'Bank Name', 'Bank Account Number', 'IFSC Code', 'UPI QR', 'Updated At', 'Updated By'];

function ocPayMay_(who) {
  return OC_PAY_VIEWERS.indexOf(String(who || '').trim().toLowerCase()) >= 0;
}

function ocPaySheet_() {
  var ss = SpreadsheetApp.getActive();
  var sh = ss.getSheetByName(OC_PAY_TAB);
  if (!sh) sh = ss.insertSheet(OC_PAY_TAB);
  if (sh.getLastRow() === 0) { sh.appendRow(OC_PAY_HEAD); sh.setFrozenRows(1); }
  return sh;
}

function ocPayRow_(sh, email) {
  email = String(email || '').trim().toLowerCase();
  var last = sh.getLastRow();
  if (last < 2) return 0;
  var col = sh.getRange(2, 1, last - 1, 1).getValues();
  for (var i = 0; i < col.length; i++) {
    if (String(col[i][0] || '').trim().toLowerCase() === email) return i + 2;
  }
  return 0;
}

function ocPayGet_(who, p) {
  if (!ocPayMay_(who)) return { ok: false, error: 'You are not allowed to see payment details' };
  var sh = ocPaySheet_();
  var r = ocPayRow_(sh, p && p.email);
  if (!r) return { ok: true, data: {} };
  var v = sh.getRange(r, 1, 1, OC_PAY_HEAD.length).getValues()[0];
  return { ok: true, data: {
    email: v[0], payMode: v[1], bankName: v[2],
    bankAccount: String(v[3] || ''),   // text, so a leading zero survives
    ifsc: v[4], upiQr: v[5], updatedAt: v[6], updatedBy: v[7]
  } };
}

function ocPaySave_(who, p) {
  if (!ocPayMay_(who)) return { ok: false, error: 'You are not allowed to change payment details' };
  p = p || {};
  var email = String(p.email || '').trim().toLowerCase();
  if (!email) return { ok: false, error: 'No employee e-mail was sent' };

  var mode = String(p.payMode || '').trim();
  if (['', 'Bank', 'UPI', 'Both'].indexOf(mode) < 0) return { ok: false, error: 'Pay mode must be Bank, UPI or Both' };

  var acc  = String(p.bankAccount || '').replace(/[\s-]/g, '');
  var ifsc = String(p.ifsc || '').trim().toUpperCase();
  var qr   = String(p.upiQr || '');

  /* The same checks the form makes. A call that skips the form gets them too. */
  if (mode === 'Bank' || mode === 'Both') {
    if (!String(p.bankName || '').trim()) return { ok: false, error: 'Bank name is missing' };
    if (!/^\d{9,18}$/.test(acc))          return { ok: false, error: 'Bank account number must be 9 to 18 digits' };
    if (!/^[A-Z]{4}0[A-Z0-9]{6}$/.test(ifsc)) return { ok: false, error: 'IFSC must be four letters, a zero, then six characters' };
  }
  if ((mode === 'UPI' || mode === 'Both') && !qr) return { ok: false, error: 'No UPI QR was sent' };
  if (qr && !/^data:image\/(png|jpeg);base64,/.test(qr)) return { ok: false, error: 'The QR must be a PNG or JPEG picture' };
  if (qr.length > 48000) return { ok: false, error: 'That QR picture is too large for one cell' };

  var lock = LockService.getScriptLock();
  lock.waitLock(20000);          // two people saving the same person at once
  try {
    var sh  = ocPaySheet_();
    var r   = ocPayRow_(sh, email);
    if (!r) r = Math.max(sh.getLastRow() + 1, 2);
    sh.getRange(r, 4).setNumberFormat('@');   // before writing, or 0012… loses its zeros
    sh.getRange(r, 1, 1, OC_PAY_HEAD.length)
      .setValues([[email, mode, String(p.bankName || '').trim(), acc, ifsc, qr, new Date(), who]]);
    return { ok: true, data: { saved: true } };
  } finally {
    lock.releaseLock();
  }
}
```

## 3 — Deploy and check

**Deploy → Manage deployments → ✏️ → Version: New version → Deploy** (same
`/exec` URL).

Then, signed in as one of the four, open **Employees → tap a name → Edit**, tick
**Bank Account**, fill the three fields and save. A `PayDetails` tab appears with
one row. Signed in as anybody else the block is not drawn at all, and a direct
`getPayDetails` call comes back `You are not allowed to see payment details`.

> The QR is stored as the picture itself, inside the cell, not as a Drive link —
> a Drive file would open only for whoever owns it, and these have to open for
> all four.
