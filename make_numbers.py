#!/usr/bin/env python3
"""Write paper/numbers.tex (LaTeX macros) and copy figures into paper/figs/
from the analysis outputs, so the paper never has hand-copied numbers.

    python make_numbers.py                       # testbed + pilot only
    python make_numbers.py results/onetrust_run1 # + the real crawl

Macros for the real crawl print a red "TBD" until a run is supplied."""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).parent
PAPER = ROOT / "paper"
(PAPER / "figs").mkdir(parents=True, exist_ok=True)


def load(p):
    p = ROOT / p
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


macros = {}


def m(name, value):
    macros[name] = value


# ---- testbed
tb = load("results/testbed_validation/summary.json")
har = load("results/testbed_validation/har_validation.json")
bench = load("results/benchmark_testbed.json")
m("TbSites", tb["sites_total"]); m("TbRuns", tb["runs_total"]); m("TbRunsOk", tb["runs_ok"])
m("TbRepeats", tb["repeats"]); m("TbStable", tb["sites_same_class_every_repeat"])
m("TbRejectVerified", tb["sites_reject_verified"]); m("TbAcceptVerified", tb["sites_accept_verified"])
m("HarRuns", har["summary"]["runs"]); m("HarLog", har["summary"]["log_requests"])
m("HarEntries", har["summary"]["har_entries"]); m("HarIdentical", har["summary"]["runs_with_identical_host_sets"])
m("LegacyPerArm", f'{bench["legacy"]["seconds_per_arm"]:.1f}')
m("NewPerArm", f'{bench["new"]["seconds_per_arm_effective"]:.1f}')
m("NewConcurrency", bench["new"]["concurrency"])
m("Speedup", f'{bench["legacy"]["seconds_per_arm"] / bench["new"]["seconds_per_arm_effective"]:.0f}')
m("NewWall", f'{bench["new"]["wall_clock_s"]:.0f}'); m("NewArms", bench["new"]["arms"])
m("LegacyWall", f'{bench["legacy"]["wall_clock_s"]:.0f}'); m("LegacyArms", bench["legacy"]["arms"])
shutil.copy(ROOT / "results/testbed_validation/fig_per_site_trackers.png",
            PAPER / "figs/testbed_per_site.png")

# ---- pilot
pl = load("pilot_results_nov13/reanalysis.json")["summary"]
m("PilotFiles", pl["files"]); m("PilotSchemas", len(pl["schemas"]))
m("PilotNoDecision", pl["runs_where_no_decision_was_made"])
m("PilotFlagged", f'{pl["flagged_third_party_requests"]:,}')
m("PilotMisclass", pl["of_which_same_registrable_domain"])
m("PilotMisclassPct", f'{100 * pl["share_misclassified"]:.0f}')
m("PilotChanged", pl["cookies_changed"]); m("PilotChangedExpiry", pl["cookies_changed_expiry_only"])
m("PilotFirstFive", f'{100 * pl["median_before_first5s_share"]:.0f}')
m("PilotBeforeGtAfter", pl["before_gt_after_runs"])

# ---- real crawl (optional)
TBD = r"\textcolor{red}{TBD}"
keys = ["Sites", "Cmp", "Banner", "RejectVerified", "AcceptVerified", "Usable",
        "Runs", "RunsOk", "MinutesWall", "LeakSites", "NewDomSites",
        "MedRejTrk", "MedAccTrk", "MedCtlTrk", "MedRejDom", "MedAccDom", "MedCtlDom",
        "MedRejCk", "MedAccCk", "MedCtlCk", "MedRejPresent", "MedAccPresent",
        "OptIn", "OptOut", "NoEffect", "Reduces", "Stops", "NoTrackers", "Excluded",
        "PRejAcc", "PRejCtl", "TopLeakDomains", "Stable", "Higher", "PreTrack",
        "MedPreCtl", "MedCtlPresent", "PreSpread", "TopPostRej", "Contradicted", "NoCmp", "NavErrors", "PAccCtl"]
for k in keys:
    m("Rc" + k, TBD)
have_real = len(sys.argv) > 1
if have_real:
    rd = Path(sys.argv[1])
    s = json.loads((rd / "summary.json").read_text(encoding="utf-8"))
    metas = sorted(rd.glob("meta_*.json"))
    wall = sum(json.loads(p.read_text(encoding="utf-8"))["wall_clock_s"] for p in metas)
    classes = dict(s["classes"])

    def cls(prefix):
        return sum(v for k, v in classes.items() if k.startswith(prefix))

    def p(key):
        w = s.get(key)
        if not w:
            return "n/a"
        # includes the relation, e.g. "< 0.001" or "= 0.003"
        return "< 0.001" if w["p"] < 0.001 else f'= {w["p"]:.3f}'

    m("RcSites", s["sites_total"]); m("RcCmp", s["sites_cmp_detected"])
    m("RcBanner", s["sites_banner_seen"]); m("RcRejectVerified", s["sites_reject_verified"])
    m("RcAcceptVerified", s["sites_accept_verified"]); m("RcUsable", s["sites_usable"])
    m("RcRuns", s["runs_total"]); m("RcRunsOk", s["runs_ok"])
    m("RcMinutesWall", f"{wall / 60:.0f}")
    m("RcLeakSites", s["sites_with_tracker_requests_after_reject"])
    m("RcNewDomSites", s["sites_with_new_tracker_domains_after_reject"])
    for arm, ab in (("reject", "Rej"), ("accept", "Acc"), ("control", "Ctl")):
        m(f"RcMed{ab}Trk", s[f"median_{arm}_post_tracker_requests"])
        m(f"RcMed{ab}Dom", s[f"median_{arm}_post_tracker_domains"])
        m(f"RcMed{ab}Ck", s[f"median_{arm}_post_tracker_cookies_added"])
    m("RcMedRejPresent", s["median_reject_post_tracker_cookies_present"])
    m("RcMedAccPresent", s["median_accept_post_tracker_cookies_present"])
    m("RcOptIn", cls("opt_in")); m("RcOptOut", cls("opt_out"))
    m("RcNoEffect", cls("reject_no_effect")); m("RcReduces", cls("reject_reduces"))
    m("RcStops", cls("reject_stops")); m("RcNoTrackers", cls("no_trackers"))
    m("RcExcluded", cls("excluded"))
    m("RcPRejAcc", p("wilcoxon_reject_vs_accept_post_tracker_requests"))
    m("RcPRejCtl", p("wilcoxon_reject_vs_control_post_tracker_requests"))
    m("RcTopLeakDomains", ", ".join(d for d, _ in s["top_domains_new_after_reject"][:5]) or "none")
    m("RcStable", s.get("sites_same_class_every_repeat", "n/a (1 repeat)"))
    m("RcHigher", cls("reject_higher"))
    m("RcPreTrack", s["sites_with_tracking_before_decision"])
    m("RcMedCtlPresent", s["median_control_post_tracker_cookies_present"])
    m("RcPreSpread", f'{100 * s.get("pre_window_relative_spread_median", 0):.0f}')
    m("RcMedPreCtl", s["median_control_pre_tracker_requests"])
    m("RcTopPostRej", ", ".join(f"{d} ({n})" for d, n in s["top_tracker_domains_after_reject"][:5]))
    m("RcContradicted", s["sites_cmp_detected"] - s["sites_reject_verified"])
    m("RcNoCmp", s["sites_total"] - s["sites_cmp_detected"])
    m("RcPAccCtl", p("wilcoxon_accept_vs_control_post_tracker_requests"))
    runs = [json.loads(l) for l in (rd / "runs.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    m("RcNavErrors", len({r["site"] for r in runs if r.get("status") != "ok"}))
    for f in ("fig_per_site_trackers.png", "fig_arm_distributions.png"):
        if (rd / f).exists():
            shutil.copy(rd / f, PAPER / "figs" / ("real_" + f.removeprefix("fig_")))

# ---- multi-CMP comparison (optional)
import csv as _csv
cmpj = ROOT / "results/cmp_comparison.json"
if cmpj.exists():
    groups = json.loads(cmpj.read_text(encoding="utf-8"))
    tag = {"OneTrust": "Ot", "Cookiebot": "Cb", "CookieYes (choice banner)": "Cy",
           "CookieYes (US opt-out only)": "Cu"}
    for g in groups:
        t = tag.get(g["group"])
        if not t:
            continue
        for k, v in g.items():
            if k != "group":
                m(f"Cmp{t}" + "".join(p.capitalize() for p in k.split("_")), v if v is not None else "--")
        if g["usable"]:
            m(f"Cmp{t}PctClean", f'{100 * g["sites_clean_opt_in"] / g["usable"]:.0f}')
            m(f"Cmp{t}PctLeak", f'{100 * g["sites_trackers_after_reject"] / g["usable"]:.0f}')
    for c, t in (("cookiebot", "Cb"), ("cookieyes", "Cy")):
        rep = ROOT / f"site_lists/sites_{c}_report.csv"
        if rep.exists():
            rows = list(_csv.DictReader(open(rep, encoding="utf-8")))
            m(f"Det{t}Cand", len(rows))
            m(f"Det{t}Kept", sum(r["decision"] == "kept" for r in rows))
            m(f"Det{t}NoBanner", sum(r["decision"].startswith("dropped: no banner") for r in rows))
            m(f"Det{t}Missing", sum("not found" in r["decision"] for r in rows))
            m(f"Det{t}OtherCmp", sum("not found" in r["decision"] and r["cmp"] not in ("", "unknown") for r in rows))
    cy = ROOT / "results/cookieyes_merged/per_site.csv"
    if cy.exists():
        m("CyNoControls", sum(r["regime"] == "no_operable_controls"
                              for r in _csv.DictReader(open(cy, encoding="utf-8"))))
    rows = []
    for g in groups:
        if g["usable"]:
            rows.append(" & ".join([g["group"].replace("CookieYes (choice banner)", "CookieYes")
                                    .replace("CookieYes (US opt-out only)", "CookieYes (US)$^\\dagger$"),
                                    str(g["usable"]),
                                    f'{g["med_reject_trk"]:g} / {g["med_control_trk"]:g} / {g["med_accept_trk"]:g}',
                                    f'{g["sites_trackers_after_reject"]}',
                                    f'{g["sites_clean_opt_in"]}',
                                    f'{g["sites_tracking_before_choice"]}']) + r" \\")
    (PAPER / "cmp_table.tex").write_text("\n".join(rows) + "\n", encoding="utf-8")
    table_rows = "\n".join(rows)
    shutil.copy(ROOT / "results/fig_cmp_comparison.png", PAPER / "figs/cmp_comparison.png")

with open(PAPER / "numbers.tex", "w", encoding="utf-8") as f:
    f.write("% generated by make_numbers.py - do not edit by hand\n")
    f.write(f"\\newif\\ifrealcrawl\\realcrawl{'true' if have_real else 'false'}\n")
    if cmpj.exists():
        f.write("\\newcommand{\\CmpTableRows}{%\n" + table_rows + "}\n")
    for k, v in macros.items():
        v = str(v).replace("%", r"\%").replace("_", r"\_").replace("<", r"$<$")
        f.write(f"\\newcommand{{\\{k}}}{{{v}}}\n")
print(f"wrote {PAPER / 'numbers.tex'} ({len(macros)} macros, real crawl: {have_real})")
