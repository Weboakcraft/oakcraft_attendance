"""Talks to the existing Google Apps Script backend — no Google Cloud project,
no service account, no billing.

The Apps Script patch (APPS_SCRIPT_PATCH.md, part C) adds two actions that
are only answered when the request carries the shared secret stored in the
script's Script Properties as ``PY_SYNC_KEY``:

* ``pyExport``  – read-only: attendance rows, users, payout and office location
                  for one month
* ``pyAudit``   – writes the nightly audit summary to its own tab
                  ("PY_Audit"); existing tabs and columns are never touched

The secret lives in GitHub → Settings → Secrets as ``OC_SYNC_KEY`` and the
``/exec`` URL as ``OC_API_URL``. Without them the nightly job does nothing.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Optional


class SheetsError(RuntimeError):
    pass


class AppsScriptClient:
    def __init__(self, url: str, key: str, timeout: float = 60.0, retries: int = 3):
        if not url or not url.startswith("https://script.google.com/"):
            raise SheetsError("OC_API_URL must be the Apps Script /exec URL")
        if not key or len(key) < 24:
            raise SheetsError("OC_SYNC_KEY must be a long random secret (24+ characters)")
        self.url, self.key, self.timeout, self.retries = url, key, timeout, retries

    def call(self, action: str, payload: Optional[dict] = None) -> dict:
        body = json.dumps({"action": action, "syncKey": self.key, "payload": payload or {}}).encode()
        last = None
        for attempt in range(self.retries):
            req = urllib.request.Request(self.url, data=body, method="POST",
                                         headers={"Content-Type": "text/plain;charset=utf-8"})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as res:
                    j = json.loads(res.read().decode("utf-8"))
            except (urllib.error.URLError, TimeoutError, ValueError) as e:
                last = e
                time.sleep(2 ** attempt)
                continue
            if not j.get("ok"):
                # never include the response body: it could carry personal data into CI logs
                raise SheetsError("%s refused: %s" % (action, str(j.get("error", "unknown"))[:120]))
            return j.get("data") or {}
        raise SheetsError("%s failed after %d attempts (%s)" % (action, self.retries, type(last).__name__))

    def export_month(self, month: str) -> dict:
        return self.call("pyExport", {"month": month})

    def write_audit(self, month: str, summary: dict) -> dict:
        return self.call("pyAudit", {"month": month, "summary": summary})
