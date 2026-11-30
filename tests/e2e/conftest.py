"""Browser test harness: serves the repo locally, swaps the live Apps Script
for MockBackend, and replaces the phone's GPS with a scriptable fake."""
from __future__ import annotations

import base64
import functools
import http.server
import json
import os
import socketserver
import threading
import time

import pytest

from mock_backend import MockBackend, reply

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SHOTS = os.environ.get("OC_SHOTS", "")

# Fake GPS. window.__geo is driven from the tests:
#   mode: 'ok' | 'deny' | 'off' | 'timeout'
#   fixes: list of {lat,lng,accuracy,delay}; each new fix is played in order to
#          every active watch, then the last one repeats.
FAKE_GEO = r"""
(function(){
  var G = window.__geo = window.__geo || {}; G.mode = G.mode || 'ok'; G.fixes = G.fixes || []; G.perm = G.perm || 'granted'; G.log = G.log || [];
  var watches = {}, nextId = 1;
  function err(code, msg){ return { code: code, message: msg, PERMISSION_DENIED:1, POSITION_UNAVAILABLE:2, TIMEOUT:3 }; }
  function fixAt(i){ var f = G.fixes.length ? G.fixes[Math.min(i, G.fixes.length-1)] : null; return f; }
  function pos(f){ return { coords: { latitude:f.lat, longitude:f.lng, accuracy:f.accuracy,
    altitude:null, altitudeAccuracy:null, heading:null, speed:null }, timestamp: Date.now() - (f.age||0) }; }
  function deliver(ok, no, opts, i, once){
    var to = (opts && opts.timeout) || 15000;
    if(G.mode === 'deny'){ setTimeout(function(){ no && no(err(1,'User denied Geolocation')); }, 30); return; }
    if(G.mode === 'off'){ setTimeout(function(){ no && no(err(2,'Location services off')); }, 30); return; }
    var f = fixAt(i);
    if(G.mode === 'timeout' || !f || (opts && opts.enableHighAccuracy === false && f.gpsOnly)){
      setTimeout(function(){ no && no(err(3,'Timeout expired')); }, Math.min(to, G.timeoutMs || 400)); return; }
    setTimeout(function(){ G.log.push({ i:i, acc:f.accuracy, hi: !!(opts && opts.enableHighAccuracy) }); ok(pos(f)); }, f.delay || 60);
  }
  var geo = {
    getCurrentPosition: function(ok, no, opts){ G.oneShots = (G.oneShots||0) + 1; deliver(ok, no, opts, G.cursor||0, true); },
    watchPosition: function(ok, no, opts){
      var id = nextId++, i = G.cursor||0;
      watches[id] = true;
      (function step(){
        if(!watches[id]) return;
        deliver(function(p){ if(!watches[id]) return; ok(p); i++; G.cursor = i; setTimeout(step, G.stepMs || 120); },
                function(e){ if(!watches[id]) return; no && no(e); if(e.code === 3 && !G.stopAfterTimeout) setTimeout(step, G.stepMs || 120); },
                opts, i, false);
      })();
      return id;
    },
    clearWatch: function(id){ delete watches[id]; }
  };
  try{ Object.defineProperty(navigator, 'geolocation', { configurable:true, get:function(){ return geo; } }); }catch(e){}
  if(navigator.permissions && navigator.permissions.query){
    var orig = navigator.permissions.query.bind(navigator.permissions);
    navigator.permissions.query = function(d){
      if(d && d.name === 'geolocation'){
        var st = { state: G.mode === 'deny' ? 'denied' : G.perm, onchange:null, addEventListener:function(){}, removeEventListener:function(){} };
        return Promise.resolve(st);
      }
      return orig(d);
    };
  }
})();
"""


class _Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


@pytest.fixture(scope="session")
def server():
    handler = functools.partial(_Quiet, directory=ROOT)
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield "http://127.0.0.1:%d/" % port
    httpd.shutdown()


@pytest.fixture(scope="session")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get("OC_CHROME") or None,
                              args=["--no-sandbox", "--disable-dev-shm-usage"])
        yield b
        b.close()


def fake_session(email: str) -> str:
    body = base64.urlsafe_b64encode(json.dumps({"e": email, "x": int(time.time() * 1000) + 30 * 864e5}).encode()).decode().rstrip("=")
    return "ocs1." + body + ".testsig"


class App:
    """One signed-in browser tab talking to a MockBackend."""

    def __init__(self, browser, server, email="mis@oakcraft.in", viewport=None, geo=None,
                 client_time=True, theme=None, block_sw=True, latency_ms=0):
        self.backend = MockBackend(me_email=email, client_time=client_time)
        self.errors: list[str] = []
        self.offline_api = False
        self.lose_replies = 0
        self.ctx = browser.new_context(viewport=viewport or {"width": 1366, "height": 860},
                                       service_workers="block" if block_sw else "allow",
                                       locale="en-IN", timezone_id="Asia/Kolkata")
        init = {"oc_tok": fake_session(email), "oc_hint": email, "oc_intro_seen": "1"}
        if theme:
            init["oc_theme"] = theme
        self.ctx.add_init_script("(function(){var s=%s;for(var k in s){try{localStorage.setItem(k,s[k]);}catch(e){}}})();" % json.dumps(init))
        self.ctx.add_init_script("window.__geo=%s;" % json.dumps(geo or {"mode": "ok", "perm": "granted", "fixes": [
            {"lat": 28.7399, "lng": 77.0547, "accuracy": 18}]}))
        self.ctx.add_init_script(FAKE_GEO)
        if latency_ms:
            # Apps Script answers take 1-3 s. Delay them inside the page (not in
            # the test process) so background requests behave like a real network.
            self.ctx.add_init_script("""(function(){ var of = window.fetch, L = %d;
              window.fetch = function(u, o){ var p = of.apply(this, arguments);
                return String(u).indexOf('script.google') >= 0 ? p.then(function(r){ return new Promise(function(res){ setTimeout(function(){ res(r); }, L); }); }) : p; };
            })();""" % int(latency_ms))
        self.ctx.route("**/*", self._route)
        self.page = self.ctx.new_page()
        self.page.on("pageerror", lambda e: self.errors.append("pageerror: %s @ %s" % (e, (e.stack or "")[:400])))
        self.page.on("console", lambda m: m.type == "error" and self.errors.append("console: %s" % m.text))
        self.page.on("response", lambda r: r.url.startswith("http://127.0.0.1") and r.status >= 400
                     and self.errors.append("missing file %s %s" % (r.status, r.url)))
        self.url = server

    def _route(self, route):
        url = route.request.url
        if url.startswith("http://127.0.0.1"):
            return route.continue_()
        if "script.google.com/macros" in url:
            if self.offline_api or self.backend.fail_next:
                if self.backend.fail_next:
                    self.backend.fail_next -= 1
                return route.abort("internetdisconnected")
            if self.lose_replies:
                # the request reaches the server and is saved, but the answer never comes back
                self.lose_replies -= 1
                reply(self.backend, route.request.post_data or "")
                return route.abort("connectionreset")
            return route.fulfill(status=200, content_type="application/json",
                                 body=reply(self.backend, route.request.post_data or ""))
        # Google sign-in, fonts, CDNs: not needed for these tests
        return route.abort()

    def open(self, view=None):
        self.page.goto(self.url + "index.html")
        self.page.wait_for_selector("#main .kpis, #main .card, #main .topbar", timeout=15000)
        if view:
            self.go(view)
        return self

    def go(self, view):
        self.page.evaluate("v => go(v)", view)
        self.page.wait_for_function("() => !document.querySelector('#main .loading-view')", timeout=15000)
        self.page.wait_for_timeout(350)

    def shot(self, name):
        if SHOTS:
            os.makedirs(SHOTS, exist_ok=True)
            self.page.screenshot(path=os.path.join(SHOTS, name + ".png"), full_page=False)

    def real_errors(self):
        # The browser logs every request the harness aborts on purpose (CDNs,
        # Google sign-in) as a console error; those are not app faults.
        return [e for e in self.errors if e.startswith("missing file") or ("ERR_FAILED" not in e and "net::" not in e
                and "Failed to load resource" not in e)]

    def close(self):
        self.ctx.close()


@pytest.fixture
def make_app(browser, server):
    apps = []

    def _make(**kw):
        a = App(browser, server, **kw)
        apps.append(a)
        return a
    yield _make
    for a in apps:
        a.close()
