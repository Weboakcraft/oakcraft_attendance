/* OakCraft Attendance — location engine (js/geo.js)
 *
 * Why this file exists
 * --------------------
 * A phone's GPS does not need the office's electricity. What a power cut takes
 * away is the office Wi-Fi, and indoors Android/iOS locate you mostly from
 * nearby Wi-Fi. Without it the phone falls back to mobile towers (±300–2000 m)
 * and to raw satellite GPS, which needs 20–90 s indoors and its first readings
 * are often ±60–150 m. The old code only ever looked at the NEWEST reading and
 * gave up a single attempt after 15 s, so a good ±25 m fix was regularly
 * replaced by a worse one a second later and the punch was refused.
 *
 * What it does now
 * ----------------
 *  - Runs a continuous high-accuracy (satellite) watch for as long as the punch
 *    screen is open, and restarts it by itself after a timeout or a dropped
 *    signal, with back-off. No Wi-Fi, no internet and no office power needed.
 *  - Keeps every reading from the last 30 s and uses the BEST one (smallest
 *    error circle), never just the latest.
 *  - Reads the permission state up front, so "location is blocked" is shown
 *    straight away instead of after a long wait, and resumes by itself the
 *    moment permission is granted.
 *  - At the moment of punching, waits up to 25 s for a qualifying reading
 *    instead of failing after one try.
 *
 * What it does NOT do: relax the rules. A punch still needs a reading that is
 *   (a) taken within the last 30 s,
 *   (b) inside the office radius, capped at 100 m whatever Settings says, and
 *   (c) accurate enough to prove (b): either ±50 m or better, or — when the
 *       error is larger — so close to the office that the WHOLE error circle
 *       is inside the radius (distance + error ≤ radius). The second case is
 *       stricter, not looser: it only accepts a reading that cannot be
 *       outside the 100 m zone even at the far edge of its error circle.
 * Only the single most accurate fresh reading is judged — never "whichever
 * reading happens to pass" — so a noisy reading can't outvote a precise one.
 * The same rules are enforced again by the backend (APPS_SCRIPT_PATCH.md).
 */
(function (root, factory) {
  var api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.OCGeo = api;
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  var RULES = Object.freeze({
    MAX_RADIUS_M: 100,      // hard ceiling — Settings can only make it smaller
    MAX_ACC_M: 50,          // a reading worse than ±50 m can't prove you are inside
    FIX_MAX_AGE_MS: 30000,  // a punch must use a reading from the last 30 s
    GOOD_ACC_M: 20,         // good enough that nothing better is worth waiting for
    PUNCH_WAIT_MS: 25000,   // how long Punch waits for a qualifying reading
    WATCH_TIMEOUT_MS: 20000,
    WATCH_MAX_MS: 600000,   // pause the watch after 10 min on the screen (battery)
    COARSE_M: 500,          // readings this bad mean "approximate location" or towers only
    COARSE_AFTER_MS: 20000, // …and if that is all we have after 20 s, say how to fix it
    RETRY_MIN_MS: 1500,
    RETRY_MAX_MS: 15000
  });

  function haversineM(la1, lo1, la2, lo2) {
    var R = 6371000, r = Math.PI / 180, dLa = (la2 - la1) * r, dLo = (lo2 - lo1) * r;
    var a = Math.pow(Math.sin(dLa / 2), 2) + Math.cos(la1 * r) * Math.cos(la2 * r) * Math.pow(Math.sin(dLo / 2), 2);
    return 2 * R * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  }

  /* Turn a browser Position into a plain, validated reading (or null). */
  function toFix(p, now) {
    if (!p || !p.coords) return null;
    var lat = Number(p.coords.latitude), lng = Number(p.coords.longitude), acc = Number(p.coords.accuracy);
    if (!isFinite(lat) || !isFinite(lng) || Math.abs(lat) > 90 || Math.abs(lng) > 180) return null;
    if (lat === 0 && lng === 0) return null;                   // "null island" = no fix
    if (!isFinite(acc) || acc <= 0) return null;               // no error circle = can't be trusted
    var ts = Number(p.timestamp);
    if (!isFinite(ts) || ts <= 0 || ts > now + 60000) ts = now; // bad phone clock: treat as now
    return { lat: lat, lng: lng, accuracy: Math.round(acc), ts: ts };
  }

  /* The office check. Strict, exactly as before: inside the radius (max 100 m)
     AND accurate to ±50 m. `none` = no office location configured. */
  function evaluate(fix, geofence) {
    var g = geofence;
    if (!(g && g.lat && g.lng)) return { ok: true, none: true };
    var set = Number(g.radius) || 0;
    var radius = set > 0 ? Math.min(set, RULES.MAX_RADIUS_M) : RULES.MAX_RADIUS_M;
    if (!fix) return { ok: false, dist: null, radius: radius, reason: 'nofix' };
    var dist = haversineM(fix.lat, fix.lng, Number(g.lat), Number(g.lng));
    var precise = fix.accuracy <= RULES.MAX_ACC_M;
    var certain = dist + fix.accuracy <= radius;      // whole error circle inside the zone
    if (dist > radius) return { ok: false, dist: dist, radius: radius, reason: precise ? 'far' : 'acc' };
    if (!precise && !certain) return { ok: false, dist: dist, radius: radius, reason: 'acc' };
    return { ok: true, dist: dist, radius: radius, reason: '', certain: certain && !precise };
  }

  /* Pick the reading to trust: the smallest error circle among the fresh ones;
     on a tie, the newest. Stale readings are never used. */
  function bestFix(samples, now, maxAge) {
    var best = null;
    for (var i = 0; i < samples.length; i++) {
      var s = samples[i];
      if (now - s.ts > (maxAge || RULES.FIX_MAX_AGE_MS)) continue;
      if (!best || s.accuracy < best.accuracy || (s.accuracy === best.accuracy && s.ts > best.ts)) best = s;
    }
    return best;
  }

  /* Error -> what to tell the employee. `kind` drives the colour and the hint. */
  function describeError(err, ctx) {
    ctx = ctx || {};
    var code = err && err.code;
    if (code === 1) return { kind: 'denied', retry: false };
    if (code === 2) return { kind: 'unavailable', retry: true };
    return { kind: 'searching', retry: true };
  }

  /* --------------------------------------------------------------------------
   * Tracker — one per punch screen.
   *   opts.geolocation  navigator.geolocation (injectable for tests)
   *   opts.permissions  navigator.permissions (optional)
   *   opts.now          clock (injectable for tests)
   *   opts.onUpdate(state)   called on every change
   * state = { fix, best, eval, status, error, searchingMs, samples }
   *   status: 'starting' | 'searching' | 'locked' | 'denied' | 'unavailable' |
   *           'unsupported' | 'insecure' | 'paused'
   * ------------------------------------------------------------------------ */
  function Tracker(opts) {
    this.o = opts || {};
    this.geo = this.o.geolocation;
    this.perms = this.o.permissions || null;
    this.now = this.o.now || function () { return Date.now(); };
    this.geofence = this.o.geofence || null;
    this.samples = [];
    this.watchId = null;
    this.retryTimer = null;
    this.pauseTimer = null;
    this.tickTimer = null;
    this.retryMs = RULES.RETRY_MIN_MS;
    this.startedAt = 0;
    this.status = 'starting';
    this.error = null;
    this.waiters = [];
    this.stopped = true;
    this.permState = 'unknown';
  }

  /* Good enough to stop waiting: ±50 m, or provably inside the zone. */
  Tracker.prototype._qualifies = function (b) {
    if (!b) return false;
    if (b.accuracy <= RULES.MAX_ACC_M) return true;
    return !!(this.geofence && evaluate(b, this.geofence).ok);
  };

  Tracker.prototype.state = function () {
    var now = this.now();
    var best = bestFix(this.samples, now);
    return {
      best: best,
      eval: evaluate(best, this.geofence),
      status: this.status,
      error: this.error,
      permission: this.permState,
      searchingMs: this.startedAt ? now - this.startedAt : 0,
      samples: this.samples.length,
      // only coarse readings for a while: "approximate location" or no satellites
      coarse: !!(best && best.accuracy >= RULES.COARSE_M && this.startedAt && now - this.startedAt >= RULES.COARSE_AFTER_MS)
    };
  };

  Tracker.prototype._emit = function () {
    if (this.o.onUpdate) { try { this.o.onUpdate(this.state()); } catch (e) {} }
  };

  Tracker.prototype.start = function () {
    var self = this;
    this.stop();
    this.stopped = false;
    this.samples = [];
    this.error = null;
    this.retryMs = RULES.RETRY_MIN_MS;
    this.startedAt = this.now();
    if (!this.geo) { this.status = 'unsupported'; this._emit(); return; }
    if (this.o.secure === false) { this.status = 'insecure'; this._emit(); return; }
    this.status = 'searching';
    this._emit();
    // Elapsed-time ticker so the screen can say "searching… 14 s"
    this.tickTimer = setInterval(function () { if (self.status === 'searching') self._emit(); }, 1000);
    this._watchPermission();
    this._quick();
    this._watch();
    this.pauseTimer = setTimeout(function () { self.pause(); }, RULES.WATCH_MAX_MS);
  };

  /* A fast, low-power first answer (cell towers / any Wi-Fi / cached). It only
     ever helps: it is kept only if it beats what we already have, and a
     tower fix is never accurate enough to unlock a punch on its own. */
  Tracker.prototype._quick = function () {
    var self = this;
    try {
      this.geo.getCurrentPosition(function (p) { self._onPos(p); },
        function (e) { if (e && e.code === 1) self._onErr(e); },
        { enableHighAccuracy: false, timeout: 10000, maximumAge: 60000 });
    } catch (e) {}
  };

  Tracker.prototype._watch = function () {
    var self = this;
    if (this.stopped) return;
    this._clearWatch();
    try {
      this.watchId = this.geo.watchPosition(
        function (p) { self.retryMs = RULES.RETRY_MIN_MS; self._onPos(p); },
        function (e) { self._onErr(e); },
        { enableHighAccuracy: true, timeout: RULES.WATCH_TIMEOUT_MS, maximumAge: 0 });
    } catch (e) {
      this._onErr({ code: 2, message: String(e && e.message || e) });
    }
  };

  Tracker.prototype._clearWatch = function () {
    if (this.watchId !== null) { try { this.geo.clearWatch(this.watchId); } catch (e) {} this.watchId = null; }
  };

  Tracker.prototype._onPos = function (p) {
    if (this.stopped) return;
    var now = this.now();
    var f = toFix(p, now);
    if (!f) return;
    if (now - f.ts > RULES.FIX_MAX_AGE_MS && this.samples.length) return; // old cached answer
    this.samples.push(f);
    // keep only what could still be used, plus a little history
    var keep = [];
    for (var i = 0; i < this.samples.length; i++) {
      if (now - this.samples[i].ts <= RULES.FIX_MAX_AGE_MS * 2) keep.push(this.samples[i]);
    }
    this.samples = keep.slice(-60);
    this.error = null;
    this.status = 'locked';
    this._emit();
    this._resolveWaiters(false);
  };

  Tracker.prototype._onErr = function (e) {
    if (this.stopped) return;
    var d = describeError(e);
    this.error = { code: e && e.code, kind: d.kind, message: e && e.message };
    if (d.kind === 'denied') {
      this.status = 'denied';
      this._clearWatch();
      this._emit();
      this._resolveWaiters(true);
      return;   // _watchPermission restarts us if the person allows it
    }
    // Timeout or temporarily unavailable: keep any fix we have, and try again.
    if (!bestFix(this.samples, this.now())) this.status = d.kind === 'unavailable' ? 'unavailable' : 'searching';
    this._emit();
    this._scheduleRetry();
  };

  Tracker.prototype._scheduleRetry = function () {
    var self = this;
    if (this.stopped || this.retryTimer) return;
    var wait = this.retryMs;
    this.retryMs = Math.min(RULES.RETRY_MAX_MS, Math.round(this.retryMs * 1.8));
    this.retryTimer = setTimeout(function () { self.retryTimer = null; self._watch(); }, wait);
  };

  Tracker.prototype._watchPermission = function () {
    var self = this;
    if (!this.perms || !this.perms.query) return;
    try {
      this.perms.query({ name: 'geolocation' }).then(function (st) {
        if (!st || self.stopped) return;
        self.permState = st.state;
        if (st.state === 'denied') { self._onErr({ code: 1, message: 'permission denied' }); }
        var onChange = function () {
          self.permState = st.state;
          if (st.state === 'granted' && (self.status === 'denied' || self.status === 'paused')) self.start();
          else if (st.state === 'denied') self._onErr({ code: 1, message: 'permission denied' });
        };
        if (st.addEventListener) st.addEventListener('change', onChange); else st.onchange = onChange;
      }, function () {});
    } catch (e) {}
  };

  Tracker.prototype.setGeofence = function (g) { this.geofence = g; this._emit(); };
  Tracker.prototype.setOnUpdate = function (fn) { this.o.onUpdate = fn; this._emit(); };
  Tracker.prototype.isRunning = function () { return !this.stopped && this.status !== 'paused'; };

  /* Promise of the reading to punch with.
     Resolves immediately with a fresh, qualifying reading if we have one;
     otherwise waits (up to PUNCH_WAIT_MS) for one to arrive, and at the end
     resolves with the best fresh reading there is (it may still fail the
     ±50 m test — the caller shows why). Rejects only when there is no fresh
     reading at all or permission is blocked. */
  Tracker.prototype.fixForPunch = function (waitMs) {
    var self = this;
    var st = this.state();
    if (st.status === 'denied') return Promise.reject(this._punchError('denied'));
    if (this._qualifies(st.best)) return Promise.resolve(st.best);
    if (this.stopped || this.status === 'paused') this.start();
    return new Promise(function (ok, no) {
      var w = { ok: ok, no: no, timer: null };
      w.timer = setTimeout(function () { self._finishWaiter(w, true); }, waitMs || RULES.PUNCH_WAIT_MS);
      self.waiters.push(w);
    });
  };

  Tracker.prototype._punchError = function (kind) {
    var e = new Error(kind === 'denied'
      ? 'Location permission is blocked — allow it for this app and try again'
      : 'Could not get a GPS fix — no Wi-Fi is needed, but the phone must see the sky: step near a window or the door and try again');
    e.geoKind = kind;
    return e;
  };

  Tracker.prototype._finishWaiter = function (w, final) {
    var i = this.waiters.indexOf(w);
    if (i < 0) return;
    var st = this.state();
    if (st.status === 'denied') { this.waiters.splice(i, 1); clearTimeout(w.timer); w.no(this._punchError('denied')); return; }
    var b = st.best;
    if (this._qualifies(b)) { this.waiters.splice(i, 1); clearTimeout(w.timer); w.ok(b); return; }
    if (!final) return;
    this.waiters.splice(i, 1); clearTimeout(w.timer);
    if (b) w.ok(b); else w.no(this._punchError('nofix'));
  };

  Tracker.prototype._resolveWaiters = function (final) {
    var list = this.waiters.slice();
    for (var i = 0; i < list.length; i++) this._finishWaiter(list[i], final);
  };

  Tracker.prototype.pause = function () {
    this._clearWatch();
    if (this.retryTimer) { clearTimeout(this.retryTimer); this.retryTimer = null; }
    if (this.tickTimer) { clearInterval(this.tickTimer); this.tickTimer = null; }
    this.status = 'paused';
    this._emit();
  };

  Tracker.prototype.stop = function () {
    this.stopped = true;
    this._clearWatch();
    if (this.retryTimer) { clearTimeout(this.retryTimer); this.retryTimer = null; }
    if (this.pauseTimer) { clearTimeout(this.pauseTimer); this.pauseTimer = null; }
    if (this.tickTimer) { clearInterval(this.tickTimer); this.tickTimer = null; }
    var list = this.waiters.slice(); this.waiters = [];
    for (var i = 0; i < list.length; i++) { clearTimeout(list[i].timer); list[i].no(this._punchError('nofix')); }
  };

  return {
    RULES: RULES,
    haversineM: haversineM,
    toFix: toFix,
    evaluate: evaluate,
    bestFix: bestFix,
    describeError: describeError,
    Tracker: Tracker
  };
});
