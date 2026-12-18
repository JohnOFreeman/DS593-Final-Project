#!/usr/bin/env python3
"""Cross-check the crawler's request log against HAR files recorded by
the browser itself (the same data DevTools' Network panel exports).

    python audit.py ... --har-dir results/<run>/har
    python validate_har.py results/<run>

For each run: requests in our log vs entries in the HAR, and the set of
hostnames in each. HAR omits a few request kinds (e.g. some HSTS internal
redirects), so small differences are expected and reported."""
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

run_dir = Path(sys.argv[1])
har_dir = run_dir / "har"
rows = []
for line in (run_dir / "runs.jsonl").read_text(encoding="utf-8").splitlines():
    r = json.loads(line)
    har = har_dir / f'{r["site"]}_{r["arm"]}_{r["rep"]}.har'
    if not har.exists():
        continue
    entries = json.loads(har.read_text(encoding="utf-8"))["log"]["entries"]
    har_hosts = {urlparse(e["request"]["url"]).hostname for e in entries}
    log_hosts = {q["host"] for q in r["requests"]}
    rows.append({
        "run": f'{r["site"]}/{r["arm"]}/{r["rep"]}',
        "log_requests": len(r["requests"]), "har_entries": len(entries),
        "hosts_only_in_log": sorted(log_hosts - har_hosts),
        "hosts_only_in_har": sorted(har_hosts - log_hosts),
    })
tot_log = sum(x["log_requests"] for x in rows)
tot_har = sum(x["har_entries"] for x in rows)
host_match = sum(not x["hosts_only_in_log"] and not x["hosts_only_in_har"] for x in rows)
for x in rows:
    print(f'{x["run"]:<34} log={x["log_requests"]:<4} har={x["har_entries"]:<4} '
          f'only_log={x["hosts_only_in_log"]} only_har={x["hosts_only_in_har"]}')
summary = {"runs": len(rows), "log_requests": tot_log, "har_entries": tot_har,
           "runs_with_identical_host_sets": host_match}
print(json.dumps(summary, indent=2))
(run_dir / "har_validation.json").write_text(json.dumps({"summary": summary, "runs": rows}, indent=2))
