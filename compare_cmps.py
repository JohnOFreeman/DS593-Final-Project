#!/usr/bin/env python3
"""Compare consent-management platforms across crawls.

    python compare_cmps.py OneTrust=results/onetrust_run1 \
        Cookiebot=results/cookiebot_run1 CookieYes=results/cookieyes_merged

Reads each run's per_site.csv (from analyze.py). CookieYes sites that only
offer a US-style "Do Not Sell or Share" opt-out (no accept button) are
reported as their own group, because "accept" there is just the default.

Writes results/cmp_comparison.csv, results/cmp_comparison.json and
results/fig_cmp_comparison.png.
"""
import csv
import json
import statistics as st
import sys
from pathlib import Path

OUT = Path("results")


def f(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def summarize(label, rows):
    use = [r for r in rows if r["usable"] == "True"]
    n = len(use)

    def med(k):
        v = [f(r[k]) for r in use if f(r[k]) is not None]
        return round(st.median(v), 2) if v else None

    def share(pred):
        return sum(1 for r in use if pred(r))

    return {
        "group": label,
        "sites_crawled": len(rows),
        "usable": n,
        "med_reject_trk": med("reject_post_tracker_requests"),
        "med_control_trk": med("control_post_tracker_requests"),
        "med_accept_trk": med("accept_post_tracker_requests"),
        "med_reject_cookies": med("reject_post_tracker_cookies_added"),
        "med_accept_cookies": med("accept_post_tracker_cookies_added"),
        "sites_trackers_after_reject": share(lambda r: (f(r["reject_post_tracker_requests"]) or 0) > 0),
        "sites_tracking_before_choice": share(lambda r: (f(r["control_pre_tracker_requests"]) or 0) > 0),
        "sites_clean_opt_in": share(lambda r: r["class"].startswith("opt_in")),
        "sites_reduces": share(lambda r: r["class"].startswith("reject_reduces")),
        "sites_no_effect_or_higher": share(lambda r: r["class"].startswith(("reject_no_effect", "reject_higher"))),
        "sites_no_trackers": share(lambda r: r["class"].startswith("no_trackers")),
        "sites_decision_not_recorded": sum(1 for r in rows if r["usable"] != "True"
                                           and r.get("cmp_present") == "True"),
    }


def main(args):
    groups = []
    for a in args:
        label, path = a.split("=", 1)
        rows = list(csv.DictReader(open(Path(path) / "per_site.csv", encoding="utf-8")))
        rows = [r for r in rows if r.get("regime") != "no_cmp"]  # CMP never seen
        # CMP present but neither a reject nor an accept control could be operated
        rows = [r for r in rows if r.get("regime") != "no_operable_controls"]
        if any(r.get("regime") == "opt_out_only" for r in rows):
            groups.append(summarize(f"{label} (choice banner)",
                                    [r for r in rows if r.get("regime") != "opt_out_only"]))
            groups.append(summarize(f"{label} (US opt-out only)",
                                    [r for r in rows if r.get("regime") == "opt_out_only"]))
        else:
            groups.append(summarize(label, rows))

    OUT.mkdir(exist_ok=True)
    with open(OUT / "cmp_comparison.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(groups[0].keys()))
        w.writeheader()
        w.writerows(groups)
    (OUT / "cmp_comparison.json").write_text(json.dumps(groups, indent=2), encoding="utf-8")
    for g in groups:
        print(g)

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    COL = {"reject": "#257de0", "control": "#00b894", "accept": "#f47230"}
    plt.rcParams.update({"font.size": 9, "axes.spines.top": False, "axes.spines.right": False,
                         "axes.edgecolor": "#999", "xtick.color": "#444", "ytick.color": "#666"})
    chg = [g for g in groups if "opt-out only" not in g["group"]]
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.1), gridspec_kw={"width_ratios": [1.1, 1]})
    x = np.arange(len(chg))
    for i, arm in enumerate(("reject", "control", "accept")):
        vals = [g[f"med_{arm}_trk"] or 0 for g in chg]
        axes[0].bar(x + (i - 1) * 0.26, vals, 0.24, color=COL[arm], label=arm)
    names = [g["group"].replace(" (choice banner)", "*") for g in chg]
    axes[0].set_xticks(x, names)
    axes[0].set_title("Median tracker requests, 20 s after decision", fontsize=9)
    axes[0].legend(frameon=False, ncol=3, loc="lower left", bbox_to_anchor=(0, -0.32), fontsize=8)
    axes[0].grid(axis="y", color="#e5e5e5", linewidth=0.6)
    axes[0].set_axisbelow(True)
    # share of usable sites still contacting trackers after reject
    shares = [100 * g["sites_trackers_after_reject"] / g["usable"] for g in chg]
    clean = [100 * g["sites_clean_opt_in"] / g["usable"] for g in chg]
    axes[1].bar(x - 0.15, shares, 0.28, color="#257de0", label="trackers after reject")
    axes[1].bar(x + 0.15, clean, 0.28, color="#9db8d9", label="clean opt-in")
    for xi, s, c in zip(x, shares, clean):
        axes[1].text(xi - 0.15, s + 1.5, f"{s:.0f}%", ha="center", fontsize=8)
        axes[1].text(xi + 0.15, c + 1.5, f"{c:.0f}%", ha="center", fontsize=8)
    axes[1].set_xticks(x, names)
    axes[1].set_ylim(0, 100)
    axes[1].set_title("% of usable sites", fontsize=9)
    axes[1].legend(frameon=False, ncol=2, loc="lower left", bbox_to_anchor=(0, -0.32), fontsize=8)
    axes[1].grid(axis="y", color="#e5e5e5", linewidth=0.6)
    axes[1].set_axisbelow(True)
    fig.tight_layout()
    fig.savefig(OUT / "fig_cmp_comparison.png", dpi=200)
    print("wrote", OUT / "fig_cmp_comparison.png")


if __name__ == "__main__":
    main(sys.argv[1:] or ["OneTrust=results/onetrust_run1", "Cookiebot=results/cookiebot_run1",
                          "CookieYes=results/cookieyes_merged"])
