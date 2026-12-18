#!/usr/bin/env python3
"""Build results/cookieyes_merged from the first CookieYes run plus the
re-run of the reject visits on the 15 US-style sites.

On those sites the first run clicked "Do Not Sell or Share" but did not
confirm it, so verification flagged the reject visits. rerun_us_optout.bat
repeated only those reject visits; this script swaps them in.

    python merge_cookieyes.py
    python analyze.py results/cookieyes_merged --figures
"""
import json
from pathlib import Path

R = Path("results")
run1 = R / "cookieyes_run1" / "runs.jsonl"
rerun = R / "cookieyes_us_optout" / "runs.jsonl"
out = R / "cookieyes_merged"


def load(p):
    return [json.loads(line) for line in open(p, encoding="utf-8") if line.strip()]


key = lambda r: (r["site"], r["arm"], r["rep"])
new = {key(r): {**r, "rerun": "us_optout_adapter"} for r in load(rerun)}
merged = [new.get(key(r), r) for r in load(run1)]

out.mkdir(exist_ok=True)
with open(out / "runs.jsonl", "w", encoding="utf-8") as f:
    for r in merged:
        f.write(json.dumps(r) + "\n")
print(f"wrote {out / 'runs.jsonl'}: {len(merged)} runs, {len(new)} reject visits replaced")
