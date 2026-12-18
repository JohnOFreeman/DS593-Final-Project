#!/usr/bin/env python3
"""Re-analyze the November 13 pilot results (produced by legacy_main.py
and two earlier versions of it) to quantify the measurement problems
that motivated the redesign.

    python pilot_reanalysis.py pilot_results_nov13
"""
import json
import sys
from datetime import datetime
from pathlib import Path

from domains import registrable_domain, tracker_category, TRACKING_CATEGORIES

d = Path(sys.argv[1] if len(sys.argv) > 1 else "pilot_results_nov13")


def norm(rec):
    """Map the three pilot schemas onto one shape."""
    if "before_consent" in rec:
        b, a = rec["before_consent"], rec["after_consent"]
        dec, act = rec["intended_decision"], rec["actual_action"]
        schema = "v3 (main.py)"
    elif "after_consent_decision" in rec:
        b, a = rec["baseline"], rec["after_consent_decision"]
        dec, act = rec.get("intended_consent_decision"), rec.get("actual_consent_action")
        schema = "v2"
    else:
        b, a = rec["baseline"], rec["after_rejection"]
        dec, act = "reject", "rejected?"
        schema = "v1"
    return schema, dec, act, b, a


rows = []
for f in sorted(d.glob("*.json")):
    rec = json.loads(f.read_text(encoding="utf-8"))
    schema, dec, act, b, a = norm(rec)
    site = registrable_domain(rec["website"].split("//")[1].split("/")[0])
    reqs_b, reqs_a = b["requests"], a["requests"]
    diffkey = "is_different_hostname" if reqs_b and "is_different_hostname" in reqs_b[0] else "is_different_host"
    flagged = [r for r in reqs_b + reqs_a if r.get(diffkey)]
    really_1p = [r for r in flagged if registrable_domain(r["hostname"]) == site]

    def ts(r):
        return datetime.fromisoformat(r["timestamp"])

    # how long was each window actually, and how front-loaded was "before"?
    span_b = (ts(reqs_b[-1]) - ts(reqs_b[0])).total_seconds() if len(reqs_b) > 1 else 0
    first5 = sum((ts(r) - ts(reqs_b[0])).total_seconds() <= 5 for r in reqs_b) if reqs_b else 0
    trk_b = sum(tracker_category(r["hostname"]) in TRACKING_CATEGORIES for r in reqs_b)
    trk_a = sum(tracker_category(r["hostname"]) in TRACKING_CATEGORIES for r in reqs_a)

    changed = rec["cookie_changes"]["changed"]
    expiry_only = sum(
        all(c["before"][k] == c["after"][k] for k in c["before"] if k != "expires")
        for c in changed)
    rows.append({
        "file": f.name, "schema": schema, "site": site, "intended": dec,
        "recorded_action": act,
        "before_requests": len(reqs_b), "after_requests": len(reqs_a),
        "before_first5s_share": round(first5 / len(reqs_b), 2) if reqs_b else None,
        "before_span_s": round(span_b, 1),
        "flagged_3p": len(flagged), "flagged_3p_actually_1p": len(really_1p),
        "tracker_before": trk_b, "tracker_after": trk_a,
        "cookies_added": len(rec["cookie_changes"]["added"]),
        "cookies_changed": len(changed), "changed_expiry_only": expiry_only,
    })

for r in rows:
    print(r)

tot_flag = sum(r["flagged_3p"] for r in rows)
tot_1p = sum(r["flagged_3p_actually_1p"] for r in rows)
tot_changed = sum(r["cookies_changed"] for r in rows)
tot_exp = sum(r["changed_expiry_only"] for r in rows)
no_click = [r for r in rows if r["recorded_action"] in ("unavailable", "other")]
summary = {
    "files": len(rows),
    "schemas": sorted({r["schema"] for r in rows}),
    "runs_where_no_decision_was_made": len(no_click),
    "flagged_third_party_requests": tot_flag,
    "of_which_same_registrable_domain": tot_1p,
    "share_misclassified": round(tot_1p / tot_flag, 3) if tot_flag else None,
    "cookies_changed": tot_changed,
    "cookies_changed_expiry_only": tot_exp,
    "median_before_first5s_share": sorted(r["before_first5s_share"] for r in rows if r["before_first5s_share"] is not None)[len(rows) // 2],
    "before_gt_after_runs": sum(r["before_requests"] > r["after_requests"] for r in rows),
}
print(json.dumps(summary, indent=2))
(d / "reanalysis.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=2))
