// Unit tests for js/geo.js — run with: node --test tests/js
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const G = require('../../js/geo.js');

const OFFICE = { lat: 28.7398, lng: 77.0546, radius: 100 };
// a point `m` metres north of the office
const north = (m) => ({ lat: OFFICE.lat + m / 111195, lng: OFFICE.lng });

/* A scriptable phone GPS. `script` is a list of events played to the active
   watch in order: {acc, at:metres-north} for a reading, {err:3} timeout,
   {err:2} unavailable, {err:1} denied. `quick` answers the one-shot call. */
function fakeGeo(script, quick) {
  let i = 0, watches = new Map(), next = 1;
  const g = {
    calls: { watch: 0, quick: 0 },
    getCurrentPosition(ok, no, o) {
      g.calls.quick++;
      setTimeout(() => {
        if (!quick) return no({ code: 3 });
        if (quick.err) return no({ code: quick.err });
        const p = north(quick.at || 0);
        ok({ coords: { latitude: p.lat, longitude: p.lng, accuracy: quick.acc }, timestamp: Date.now() - (quick.age || 0) });
      }, 500);
    },
    watchPosition(ok, no) {
      g.calls.watch++;
      const id = next++;
      watches.set(id, true);
      const step = () => {
        if (!watches.get(id)) return;
        const ev = script[Math.min(i, script.length - 1)];
        i++;
        if (!ev) return;
        if (ev.err) { no({ code: ev.err }); if (ev.err === 3) return; return; }
        const p = north(ev.at || 0);
        ok({ coords: { latitude: p.lat, longitude: p.lng, accuracy: ev.acc }, timestamp: Date.now() - (ev.age || 0) });
        setTimeout(step, ev.gap || 2000);
      };
      setTimeout(step, (script[0] && script[0].first) || 2000);
      return id;
    },
    clearWatch(id) { watches.delete(id); }
  };
  return g;
}

function run(t, geo, perms, geofence) {
  t.mock.timers.enable({ apis: ['setTimeout', 'setInterval', 'Date'], now: 1_800_000_000_000 });
  const states = [];
  const tr = new G.Tracker({ geolocation: geo, permissions: perms, geofence: geofence || OFFICE,
    onUpdate: (s) => states.push(s) });
  tr.start();
  return { tr, states, tick: (ms) => t.mock.timers.tick(ms), last: () => tr.state() };
}

test('rules are the strict ones: 100 m ceiling, ±50 m, 30 s', () => {
  assert.equal(G.RULES.MAX_RADIUS_M, 100);
  assert.equal(G.RULES.MAX_ACC_M, 50);
  assert.equal(G.RULES.FIX_MAX_AGE_MS, 30000);
});

test('evaluate: inside / outside / poor accuracy / radius capped at 100 m', () => {
  const ts = Date.now();
  const fx = (m, acc) => ({ ...north(m), accuracy: acc, ts });
  assert.equal(G.evaluate(fx(40, 20), OFFICE).ok, true);
  assert.equal(G.evaluate(fx(99, 20), OFFICE).ok, true);
  const out = G.evaluate(fx(101, 10), OFFICE);
  assert.equal(out.ok, false); assert.equal(out.reason, 'far');
  const acc = G.evaluate(fx(60, 51), OFFICE);
  assert.equal(acc.ok, false); assert.equal(acc.reason, 'acc');           // 60 m ± 51 m: could be outside
  const sure = G.evaluate(fx(20, 70), OFFICE);
  assert.equal(sure.ok, true); assert.equal(sure.certain, true);          // 20 m ± 70 m: provably inside
  assert.equal(G.evaluate(fx(31, 70), OFFICE).ok, false);                 // 31 + 70 > 100
  assert.equal(G.evaluate(fx(99, 50), OFFICE).ok, true);                  // the old ±50 m rule still applies
  assert.equal(G.evaluate(fx(101, 300), OFFICE).ok, false);               // outside the radius: never
  const wide = G.evaluate(fx(150, 10), { ...OFFICE, radius: 500 });
  assert.equal(wide.ok, false); assert.equal(wide.radius, 100);            // Settings can't widen it
  assert.equal(G.evaluate(fx(40, 10), { ...OFFICE, radius: 60 }).radius, 60); // but can narrow it
  assert.equal(G.evaluate(null, OFFICE).reason, 'nofix');
  assert.equal(G.evaluate(fx(5000, 10), null).none, true);
});

test('bestFix ignores stale readings and picks the smallest error circle', () => {
  const now = 1_000_000;
  const s = [{ lat: 1, lng: 1, accuracy: 12, ts: now - 31000 },   // best, but too old
             { lat: 1, lng: 1, accuracy: 40, ts: now - 5000 },
             { lat: 1, lng: 1, accuracy: 25, ts: now - 20000 },
             { lat: 1, lng: 1, accuracy: 70, ts: now - 1000 }];
  assert.equal(G.bestFix(s, now).accuracy, 25);
  assert.equal(G.bestFix([s[0]], now), null);
});

test('toFix rejects junk readings', () => {
  const now = Date.now();
  assert.equal(G.toFix({ coords: { latitude: 0, longitude: 0, accuracy: 5 } }, now), null);
  assert.equal(G.toFix({ coords: { latitude: 28, longitude: 77, accuracy: 0 } }, now), null);
  assert.equal(G.toFix({ coords: { latitude: NaN, longitude: 77, accuracy: 5 } }, now), null);
  assert.equal(G.toFix({ coords: { latitude: 28, longitude: 77, accuracy: 5 }, timestamp: now + 9e9 }, now).ts, now);
});

// ---- the eight field conditions ------------------------------------------------

test('1. office power + Wi-Fi: quick fix is accurate, punch allowed at once', async (t) => {
  const geo = fakeGeo([{ acc: 12, at: 30 }], { acc: 15, at: 30 });
  const r = run(t, geo);
  r.tick(600);
  assert.equal(r.last().status, 'locked');
  assert.equal(r.last().eval.ok, true);
  const fix = await r.tr.fixForPunch();
  assert.ok(fix.accuracy <= 50);
  r.tr.stop();
});

test('2. power cut (no Wi-Fi): tower fix + GPS timeouts, then satellites lock — punch allowed', async (t) => {
  // tower fix ±900 m, two watch timeouts, then GPS readings improving 120 -> 60 -> 28 -> 70
  const geo = fakeGeo([{ err: 3 }, { err: 3 }, { acc: 120, at: 30 }, { acc: 60, at: 30 }, { acc: 28, at: 30 }, { acc: 70, at: 30 }],
                      { acc: 900, at: 300 });
  const r = run(t, geo);
  r.tick(600);
  assert.equal(r.last().eval.ok, false);                     // a tower fix can never unlock a punch
  assert.equal(r.last().eval.reason, 'acc');
  let done = false;
  const p = r.tr.fixForPunch().then((f) => { done = true; return f; });   // employee taps Punch while still searching
  for (let k = 0; k < 40 && !done; k++) { r.tick(1000); await Promise.resolve(); }
  const fix = await p;
  assert.ok(geo.calls.watch >= 3, 'watch restarted after timeouts');
  assert.equal(fix.accuracy, 60);                            // 30 m ± 60 m is already provably inside
  r.tick(2100);                                              // ±28 arrives, then a worse ±70…
  r.tick(2100);
  assert.equal(r.last().best.accuracy, 28);                  // …which does NOT replace the good one
  assert.equal(r.last().eval.ok, true);
  r.tr.stop();
});

test('3. office Wi-Fi unavailable, GPS only (quick call times out) — still locks', async (t) => {
  const geo = fakeGeo([{ err: 3 }, { acc: 35, at: 60, first: 9000 }], null);
  const r = run(t, geo);
  for (let k = 0; k < 30; k++) r.tick(1000);
  assert.equal(r.last().status, 'locked');
  assert.equal(r.last().eval.ok, true);
  r.tr.stop();
});

test('4. mobile data on, no Wi-Fi: location does not depend on the network at all', (t) => {
  // the engine never touches the network; same as GPS-only
  const src = require('node:fs').readFileSync(require.resolve('../../js/geo.js'), 'utf8');
  assert.ok(!/fetch\(|XMLHttpRequest|navigator\.connection/.test(src));
  const geo = fakeGeo([{ acc: 22, at: 10 }], null);
  const r = run(t, geo);
  r.tick(2500);
  assert.equal(r.last().eval.ok, true);
  r.tr.stop();
});

test('5. GPS drops out for a while (tunnel / basement): keeps retrying with back-off, recovers', (t) => {
  const geo = fakeGeo([{ err: 2 }, { err: 2 }, { err: 2 }, { acc: 30, at: 20 }], null);
  const r = run(t, geo);
  r.tick(2500);
  assert.equal(r.last().status, 'unavailable');
  for (let k = 0; k < 60; k++) r.tick(1000);
  assert.equal(r.last().status, 'locked');
  assert.ok(geo.calls.watch >= 4);
  r.tr.stop();
});

test('6. location permission blocked: reported at once, punch refused, resumes when allowed', async (t) => {
  let listener = null;
  const st = { state: 'denied', addEventListener: (_n, f) => { listener = f; } };
  const perms = { query: () => Promise.resolve(st) };
  const geo = fakeGeo([{ acc: 15, at: 10 }], null);
  const r = run(t, geo, perms);
  await Promise.resolve(); await Promise.resolve();
  assert.equal(r.last().status, 'denied');
  await assert.rejects(r.tr.fixForPunch(), /permission is blocked/);
  st.state = 'granted'; listener();                         // person allows it in settings
  r.tick(2500);
  assert.equal(r.last().status, 'locked');
  r.tr.stop();
});

test('7. inside the 100 m radius with a good fix: allowed', (t) => {
  const r = run(t, fakeGeo([{ acc: 18, at: 85 }], null));
  r.tick(2500);
  assert.equal(r.last().eval.ok, true);
  assert.ok(r.last().eval.dist < 100);
  r.tr.stop();
});

test('8. outside the radius — even with a perfect fix — refused', async (t) => {
  const r = run(t, fakeGeo([{ acc: 5, at: 140 }], null));
  r.tick(2500);
  assert.equal(r.last().eval.ok, false);
  assert.equal(r.last().eval.reason, 'far');
  const fix = await r.tr.fixForPunch();                     // a fix is returned…
  assert.equal(G.evaluate(fix, OFFICE).ok, false);           // …and the caller refuses it
  r.tr.stop();
});

test('punch never uses a reading older than 30 s', async (t) => {
  const r = run(t, fakeGeo([{ acc: 20, at: 10, gap: 999999 }], null));
  r.tick(2500);
  assert.equal(r.last().eval.ok, true);
  r.tick(31000);                                            // no new readings for 31 s
  assert.equal(r.last().best, null);
  const p = r.tr.fixForPunch(5000);
  r.tick(5000);
  await assert.rejects(p, /Could not get a GPS fix/);
  r.tr.stop();
});

test('accuracy stuck at ±60 m, 50 m away: waits, then hands back the reading — which the rule refuses', async (t) => {
  const r = run(t, fakeGeo([{ acc: 60, at: 50 }], null));
  r.tick(2500);
  const p = r.tr.fixForPunch();
  for (let k = 0; k < 26; k++) r.tick(1000);
  const fix = await p;
  assert.equal(fix.accuracy, 60);
  assert.equal(G.evaluate(fix, OFFICE).reason, 'acc');
  r.tr.stop();
});


test('power cut, deep inside the building: ±65 m that is provably inside unlocks the punch at once', async (t) => {
  const r = run(t, fakeGeo([{ acc: 65, at: 15 }], null));
  r.tick(2500);
  assert.equal(r.last().eval.ok, true);
  assert.equal(r.last().eval.certain, true);
  const fix = await r.tr.fixForPunch();          // no 25 s wait
  assert.equal(fix.accuracy, 65);
  r.tr.stop();
});

test('a noisy reading can never outvote a precise one that says "outside"', (t) => {
  // precise ±8 m at 140 m (outside) and noisy ±70 m at 10 m ("inside")
  const r = run(t, fakeGeo([{ acc: 8, at: 140 }, { acc: 70, at: 10 }], null));
  r.tick(2500); r.tick(2100);
  assert.equal(r.last().best.accuracy, 8);
  assert.equal(r.last().eval.ok, false);
  assert.equal(r.last().eval.reason, 'far');
  r.tr.stop();
});

test('only approximate (±1500 m) readings for 20 s: flagged so the app can explain "precise location"', (t) => {
  const r = run(t, fakeGeo([{ acc: 1500, at: 30 }], null));
  r.tick(2500);
  assert.equal(r.last().coarse, false);           // too early to say
  for (let k = 0; k < 20; k++) r.tick(1000);
  assert.equal(r.last().coarse, true);
  assert.equal(r.last().eval.ok, false);
  r.tr.stop();
});

test('a running tracker can hand its readings to a new screen (warm start)', (t) => {
  const r = run(t, fakeGeo([{ acc: 22, at: 10 }], null));
  r.tick(2500);
  let got = null;
  r.tr.setOnUpdate((s) => { got = s; });
  assert.ok(got && got.best && got.best.accuracy === 22);
  assert.equal(r.tr.isRunning(), true);
  r.tr.stop();
  assert.equal(r.tr.isRunning(), false);
});
