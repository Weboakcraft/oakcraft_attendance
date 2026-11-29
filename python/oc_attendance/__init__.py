"""OakCraft Attendance — Python engine.

The live app (GitHub Pages + Google Apps Script) records punches. This package
does the heavy, after-the-fact work for free on GitHub Actions:

* ``timeparse``  – reads every time format the Sheet produces
* ``geo``        – the 100 m / ±50 m office rule (same as js/geo.js)
* ``rules``      – late arrival, early departure, working hours, overtime
* ``analytics``  – per-person and per-day attendance statistics
* ``payroll``    – the payout formula, re-computed and reconciled
* ``validation`` – data-quality checks on the attendance sheet
* ``reports``    – CSV / Excel exports (formula-injection safe)
* ``sheets``     – talks to the Apps Script backend with a shared secret
* ``cli``        – ``python -m oc_attendance nightly | report | check``

Nothing here changes how a punch is taken; the Sheet stays the single source
of truth and no existing column is ever rewritten.
"""

__version__ = "2.0.0"
