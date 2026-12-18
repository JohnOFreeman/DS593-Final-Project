#!/usr/bin/env python3
"""
Analyze a crawl produced by audit.py.

    python analyze.py results/run_YYYYMMDD_HHMM [--figures]

Outputs (in the run folder):
    per_run.csv        one row per (site, arm, repeat)
    per_site.csv       one row per site: arms side by side + classification
    summary.json       headline numbers used in the paper/slides
    fig_*.png          figures (with --figures)

Definitions (all over the identical post-decision window [T, T+post]):
    3p request      request whose eTLD+1 differs from the page's eTLD+1
    tracker request 3p request to a host in domains.TRACKER_CATEGORIES with
                    category advertising / analytics / social
    tracker cookie  cookie added during the window that is third-party, on a
                    known tracker domain, or has a well-known tracking-script
                    name such as _ga / _fbp (CMP cookies excluded)
"""

from __future__ import annotations

import argparse
import json
import statistics as st
from collections import Counter, defaultdict
from pathlib import Path

from consent_state import verify
from domains import TRACKING_CATEGORIES, is_tracker_cookie_name, registrable_domain

CMP_COOKIES = ("OptanonConsent", "OptanonAlertBoxClosed", "eupubconsent",
               "OTAdditionalConsentString", "euconsent", "CookieConsent",
               "cookieyes-consent", "viewed_cookie_policy", "cookielawinfo-checkbox-",
               "CookieLawInfoConsent", "CookieConsentBulkSetting")


def is_cmp_cookie(c):
    return c["name"].startswith(CMP_COOKIES) or c.get("category") == "cmp"


def run_metrics(r: dict) -> dict:
    # re-derive verification from the stored consent state, so fixes to the
    # verifier apply to old crawls without re-crawling
    if r.get("status") == "ok" and r.get("consent_state") is not None:
        r["consent_verified"] = verify(r["arm"], r["consent_state"])
        # opt-out-only (US) banners have no accept control: tracking is on by
        # default, so the accept arm is the default state, not a decision
        if r["arm"] == "accept" and r.get("action_method") == "failed":
            r["consent_verified"] = "default_on" if not r["consent_state"].get("decided") else r["consent_verified"]
    out = {k: r.get(k) for k in ("site", "name", "arm", "rep", "status",
                                 "action_method", "consent_verified", "cmp",
                                 "onetrust_banner_visible", "banner_visible", "duration_s",
                                 "failed_requests")}
    for phase in ("pre", "post"):
        reqs = [q for q in r["requests"] if q["phase"] == phase]
        tp = [q for q in reqs if q["third_party"]]
        trk = [q for q in tp if q["category"] in TRACKING_CATEGORIES]
        out[f"{phase}_requests"] = len(reqs)
        out[f"{phase}_3p_requests"] = len(tp)
        out[f"{phase}_3p_domains"] = len({registrable_domain(q["host"]) for q in tp})
        out[f"{phase}_tracker_requests"] = len(trk)
        out[f"{phase}_tracker_domains"] = len({registrable_domain(q["host"]) for q in trk})
    added = [c for c in r["cookie_diff"]["added"] if not is_cmp_cookie(c)]
    out["post_cookies_added"] = len(added)
    out["post_3p_cookies_added"] = sum(c["third_party"] for c in added)
    out["post_tracker_cookies_added"] = sum(
        bool(c["third_party"] or c["category"] in TRACKING_CATEGORIES
             or is_tracker_cookie_name(c["name"])) for c in added)
    present = [c for c in r["cookies_post"] if not is_cmp_cookie(c)]
    out["post_tracker_cookies_present"] = sum(
        bool(c["third_party"] or c["category"] in TRACKING_CATEGORIES
             or is_tracker_cookie_name(c["name"])) for c in present)
    out["cookie_expiry_refreshes"] = r["cookie_diff"].get("expiry_refreshed", 0)
    post_trk = {registrable_domain(q["host"]) for q in r["requests"]
                if q["phase"] == "post" and q["third_party"]
                and q["category"] in TRACKING_CATEGORIES}
    pre_trk = {registrable_domain(q["host"]) for q in r["requests"]
               if q["phase"] == "pre" and q["third_party"]
               and q["category"] in TRACKING_CATEGORIES}
    out["post_tracker_domain_list"] = sorted(post_trk)
    out["new_tracker_domains_after_decision"] = sorted(post_trk - pre_trk)
    return out


def load_runs(run_dir: Path) -> list[dict]:
    rows = []
    for line in (run_dir / "runs.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    # if a (site, arm, rep) was re-run (resume), keep the last ok record
    last = {}
    for r in rows:
        key = (r["site"], r["arm"], r["rep"])
        if r.get("status") == "ok" or key not in last:
            last[key] = r
    return list(last.values())


def median(xs):
    xs = [x for x in xs if x is not None]
    return st.median(xs) if xs else None


def classify(site_arms: dict) -> str:
    """Behaviour class from median post-window tracker requests per arm.
    `tol` absorbs page noise: an arm counts as 'about the same' as
    another if within max(2, 20%)."""
    rj, ac, co = (site_arms.get(a, {}).get("post_tracker_requests") for a in
                  ("reject", "accept", "control"))
    if None in (rj, ac, co):
        return "incomplete"

    def same(a, b):
        return abs(a - b) <= max(2, 0.2 * max(a, b))

    if ac == 0 and rj == 0 and co == 0:
        return "no_trackers_observed"
    if rj == 0 and same(co, rj) and ac > 0:
        return "opt_in (control≈reject<accept)"
    if rj == 0 and same(co, ac) and ac > 0:
        return "opt_out (control≈accept, reject stops)"
    if rj == 0:
        return "reject_stops_trackers"
    if same(rj, ac):
        return "reject_no_effect (reject≈accept)"
    if rj < ac:
        return "reject_reduces_but_trackers_remain"
    return "reject_higher_than_accept"


def analyze(run_dir: Path, figures: bool) -> dict:
    runs = load_runs(run_dir)
    per_run = [run_metrics(r) for r in runs]

    # ---- per_run.csv
    import csv
    cols = [k for k in per_run[0].keys() if not k.endswith("_list") and
            k != "new_tracker_domains_after_decision"]
    with open(run_dir / "per_run.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols + ["post_tracker_domains_list"],
                           extrasaction="ignore")
        w.writeheader()
        for m in per_run:
            w.writerow({**m, "post_tracker_domains_list": " ".join(m["post_tracker_domain_list"])})

    # ---- aggregate repeats -> per site/arm medians
    by_site = defaultdict(lambda: defaultdict(list))
    for m in per_run:
        by_site[m["site"]][m["arm"]].append(m)

    metrics = ["post_3p_requests", "post_3p_domains", "post_tracker_requests",
               "post_tracker_domains", "post_tracker_cookies_added",
               "post_tracker_cookies_present",
               "pre_3p_requests", "pre_tracker_requests"]
    sites = []
    for site, arms in sorted(by_site.items()):
        row = {"site": site, "name": next(iter(arms.values()))[0]["name"]}
        site_arms = {}
        ok = True
        for arm, ms in arms.items():
            good = [m for m in ms if m["status"] == "ok"]
            if not good:
                ok = False
                continue
            agg = {k: median([m[k] for m in good]) for k in metrics}
            agg["consent_verified"] = Counter(m["consent_verified"] for m in good).most_common(1)[0][0]
            agg["action_method"] = Counter(m["action_method"] for m in good).most_common(1)[0][0]
            agg["new_tracker_domains"] = sorted({d for m in good
                                                 for d in m["new_tracker_domains_after_decision"]})
            agg["n"] = len(good)
            site_arms[arm] = agg
            for k, v in agg.items():
                row[f"{arm}_{k}"] = " ".join(v) if isinstance(v, list) else v
        cmps_seen = Counter(m["cmp"] for ms in arms.values() for m in ms
                            if m["cmp"] not in (None, "unknown"))
        row["cmp"] = cmps_seen.most_common(1)[0][0] if cmps_seen else "unknown"
        row["cmp_present"] = bool(cmps_seen)
        row["banner_seen"] = any(m.get("banner_visible") if m.get("banner_visible") is not None
                                 else m.get("onetrust_banner_visible")
                                 for ms in arms.values() for m in ms)
        row["reject_verified"] = site_arms.get("reject", {}).get("consent_verified") in ("verified", "partial", "optout")
        row["accept_verified"] = site_arms.get("accept", {}).get("consent_verified") in ("verified", "default_on")
        default_on = site_arms.get("accept", {}).get("consent_verified") == "default_on"
        us_link = str(site_arms.get("reject", {}).get("action_method", "")).startswith("ccpa_optout")
        row["regime"] = ("no_cmp" if not cmps_seen else
                         "opt_out_only" if default_on and us_link else
                         "no_operable_controls" if default_on else
                         "choice_banner")
        row["usable"] = (ok and row["reject_verified"] and row["accept_verified"]
                         and all(x in site_arms for x in ("reject", "accept", "control")))
        row["class"] = classify(site_arms) if row["usable"] else "excluded"
        rj = site_arms.get("reject", {})
        row["reject_tracker_leak"] = bool(rj.get("post_tracker_requests"))
        row["reject_new_tracker_domains"] = " ".join(rj.get("new_tracker_domains", []))
        sites.append((row, site_arms))

    rows = [r for r, _ in sites]
    allkeys = []
    for r in rows:
        for k in r:
            if k not in allkeys:
                allkeys.append(k)
    with open(run_dir / "per_site.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=allkeys)
        w.writeheader()
        w.writerows(rows)

    # ---- headline numbers
    usable = [(r, a) for r, a in sites if r["usable"]]
    summary = {
        "sites_total": len(sites),
        "sites_cmp_detected": sum(r["cmp_present"] for r in rows),
        "sites_banner_seen": sum(r["banner_seen"] for r in rows),
        "sites_reject_verified": sum(r["reject_verified"] for r in rows),
        "sites_accept_verified": sum(r["accept_verified"] for r in rows),
        "sites_usable": len(usable),
        "action_methods_reject": Counter(a.get("reject", {}).get("action_method")
                                         for _, a in sites).most_common(),
        "classes": Counter(r["class"] for r in rows).most_common(),
        "runs_total": len(per_run),
        "runs_ok": sum(m["status"] == "ok" for m in per_run),
        "median_run_seconds": median([m["duration_s"] for m in per_run]),
    }
    for arm in ("reject", "accept", "control"):
        for k in ("post_3p_requests", "post_3p_domains", "post_tracker_requests",
                  "post_tracker_domains", "post_tracker_cookies_added",
                  "post_tracker_cookies_present", "pre_3p_requests"):
            summary[f"median_{arm}_{k}"] = median([a[arm][k] for _, a in usable if arm in a])
    summary["sites_with_tracker_requests_after_reject"] = sum(
        r["reject_tracker_leak"] for r, _ in usable)
    # tracking before any decision: control arm, pre-decision window
    pre_ctl = [a["control"]["pre_tracker_requests"] for _, a in usable if "control" in a]
    summary["sites_with_tracking_before_decision"] = sum(v > 0 for v in pre_ctl)
    summary["median_control_pre_tracker_requests"] = median(pre_ctl)
    summary["sites_with_new_tracker_domains_after_reject"] = sum(
        bool(r["reject_new_tracker_domains"]) for r, _ in usable)
    post_rej = Counter()
    by_site_rej = defaultdict(set)
    for m in per_run:
        if m["arm"] == "reject" and m["status"] == "ok" and m["site"] in {r["site"] for r, _ in usable}:
            by_site_rej[m["site"]].update(m["post_tracker_domain_list"])
    for doms in by_site_rej.values():
        post_rej.update(doms)
    summary["top_tracker_domains_after_reject"] = post_rej.most_common(8)
    leak_domains = Counter(d for r, _ in usable
                           for d in r["reject_new_tracker_domains"].split() if d)
    summary["top_domains_new_after_reject"] = leak_domains.most_common(10)

    # paired tests (reject vs accept, reject vs control)
    try:
        from scipy.stats import wilcoxon
        for a, b in (("reject", "accept"), ("reject", "control"), ("accept", "control")):
            for k in ("post_tracker_requests", "post_3p_requests"):
                xs = [(s[a][k], s[b][k]) for _, s in usable if a in s and b in s]
                diffs = [x - y for x, y in xs]
                if len(xs) >= 6 and any(diffs):
                    res = wilcoxon([x for x, _ in xs], [y for _, y in xs])
                    summary[f"wilcoxon_{a}_vs_{b}_{k}"] = {
                        "n": len(xs), "median_diff": median(diffs),
                        "p": float(res.pvalue)}
    except Exception as e:  # scipy optional
        summary["wilcoxon_error"] = str(e)

    # pre-window agreement across arms (sanity check: should be ~equal)
    pre = [(a["reject"]["pre_3p_requests"], a["accept"]["pre_3p_requests"],
            a["control"]["pre_3p_requests"]) for _, a in usable
           if all(x in a for x in ("reject", "accept", "control"))]
    if pre:
        spreads = [(max(t) - min(t)) / max(1, max(t)) for t in pre]
        summary["pre_window_relative_spread_median"] = median(spreads)

    # repeat stability (if repeats > 1): same class across repeats?
    reps = sorted(Counter(m["rep"] for m in per_run))
    summary["repeats"] = len(reps)
    if len(reps) > 1:
        stable, n = 0, 0
        usable_sites = {r["site"] for r, _ in usable}
        for site, arms in by_site.items():
            if site not in usable_sites:
                continue
            classes = set()
            for rep in reps:
                sa = {arm: {"post_tracker_requests": m["post_tracker_requests"]}
                      for arm, ms in arms.items() for m in ms
                      if m["rep"] == rep and m["status"] == "ok"}
                if len(sa) == 3:
                    classes.add(classify(sa))
            if classes:
                n += 1
                stable += len(classes) == 1
        summary["sites_same_class_every_repeat"] = f"{stable}/{n}"

    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2))
    if figures:
        make_figures(run_dir, usable, runs[0].get("post_s", 20) if runs else 20)
    return summary


def make_figures(run_dir: Path, usable, post_s: float = 20):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    COL = {"reject": "#257de0", "accept": "#f47230", "control": "#00b894"}
    plt.rcParams.update({"font.size": 9, "axes.spines.top": False,
                         "axes.spines.right": False, "axes.edgecolor": "#999",
                         "axes.labelcolor": "#191919", "xtick.color": "#666",
                         "ytick.color": "#666"})

    # Fig 1: per-site post-window tracker requests, three arms
    data = sorted(usable, key=lambda t: -t[1]["accept"]["post_tracker_requests"])
    names = [r["site"] for r, _ in data]
    wide = len(names) > 15
    fig, ax = plt.subplots(figsize=(10, 0.16 * len(names) + 1.2) if wide else (7, max(2.5, 0.22 * len(names) + 1)))
    import numpy as np
    y = np.arange(len(names))
    h = 0.26
    for i, arm in enumerate(("accept", "control", "reject")):
        vals = [a[arm]["post_tracker_requests"] for _, a in data]
        ax.barh(y + (i - 1) * h, vals, height=h - 0.03, color=COL[arm], label=arm)
    ax.set_yticks(y, names)
    ax.invert_yaxis()
    ax.set_xlabel(f"Tracker requests in the {post_s:g} s after the decision")
    ax.legend(frameon=False, ncol=3, loc="lower left", bbox_to_anchor=(0, 1.0))
    ax.grid(axis="x", color="#e5e5e5", linewidth=0.6)
    ax.set_axisbelow(True)
    fig.tight_layout()
    fig.savefig(run_dir / "fig_per_site_trackers.png", dpi=200)
    plt.close(fig)

    # Fig 2: distribution summary (box + points) per arm
    fig, axes = plt.subplots(1, 2, figsize=(7, 2.8))
    for ax, k, lab in ((axes[0], "post_tracker_requests", "Tracker requests"),
                       (axes[1], "post_3p_domains", "Distinct 3p domains")):
        arms = ("reject", "control", "accept")
        vals = [[a[arm][k] for _, a in usable] for arm in arms]
        bp = ax.boxplot(vals, tick_labels=arms, widths=0.5, showfliers=False,
                        medianprops={"color": "#191919"})
        for i, (arm, v) in enumerate(zip(arms, vals)):
            jitter = np.random.default_rng(0).uniform(-0.12, 0.12, len(v))
            ax.scatter(np.full(len(v), i + 1) + jitter, v, s=10, color=COL[arm],
                       alpha=0.8, linewidths=0)
        ax.set_title(lab + " (post-decision)", fontsize=9)
        ax.grid(axis="y", color="#e5e5e5", linewidth=0.6)
        ax.set_axisbelow(True)
    fig.tight_layout()
    fig.savefig(run_dir / "fig_arm_distributions.png", dpi=200)
    plt.close(fig)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("run_dir", type=Path)
    ap.add_argument("--figures", action="store_true")
    a = ap.parse_args()
    s = analyze(a.run_dir, a.figures)
    print(json.dumps(s, indent=2))
