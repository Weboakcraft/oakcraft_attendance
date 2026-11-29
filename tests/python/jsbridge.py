"""Run functions taken straight out of index.html in Node, so Python can be
checked against the exact JavaScript the app runs."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def node_available() -> bool:
    return shutil.which("node") is not None


def _extract(src: str, name: str) -> str:
    m = re.search(r"(?:^|\n)(function %s\s*\()" % re.escape(name), src)
    if m:
        i = src.index("{", m.end())
        depth = 0
        for j in range(i, len(src)):
            if src[j] == "{":
                depth += 1
            elif src[j] == "}":
                depth -= 1
                if depth == 0:
                    return src[m.start(1):j + 1]
    m = re.search(r"\n(const %s\s*=[^\n]*)" % re.escape(name), src)
    if m:
        return m.group(1)
    raise KeyError(name)


def run(names, expr: str, data):
    src = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
    code = "\n".join(_extract(src, n) for n in names)
    prog = code + "\nconst DATA = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n" \
                  "process.stdout.write(JSON.stringify((function(){ return " + expr + "; })()));"
    out = subprocess.run(["node", "-e", prog], input=json.dumps(data), capture_output=True, text=True,
                         timeout=60, env={**os.environ, "TZ": "Asia/Kolkata"})
    if out.returncode:
        raise RuntimeError(out.stderr[-2000:])
    return json.loads(out.stdout)
