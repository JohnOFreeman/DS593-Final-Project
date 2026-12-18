"""Draw Figures 2-4 of the final report from the crawl results.

Run from the repository root:  python paper/make_report_figures.py
Writes paper/figs/fig2_testbed.png, fig3_onetrust_sites.png, fig4_cmp_comparison.png.

Fig 2 (testbed): grouped bars with every value labelled, and a visible stub +
"0" label where a visit made no tracker requests.
Fig 3 (30 OneTrust sites): dot plot on a square-root axis; every visit is a marker, so
zeros sit visibly on the 0 line instead of disappearing.
"""
import csv, sys
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / "paper" / "figs"
OUT.mkdir(parents=True, exist_ok=True)
COL = {"reject": "#257de0", "control": "#00b894", "accept": "#f47230"}
MARK = {"reject": "o", "control": "D", "accept": "s"}
TXT, TXT2, GRID = "#191919", "#666666", "#e5e5e5"
ORDER = ("reject", "control", "accept")
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 7.5, "axes.spines.top": False,
                     "axes.spines.right": False, "axes.edgecolor": "#999999", "axes.labelcolor": TXT,
                     "xtick.color": TXT2, "ytick.color": TXT, "axes.linewidth": 0.6})

def load(p):
    rows = [r for r in csv.DictReader(open(p)) if r["usable"] == "True"]
    for r in rows:
        for a in ORDER: r[a] = float(r[f"{a}_post_tracker_requests"])
    return sorted(rows, key=lambda r: -r["accept"])

def fmt(v): return f"{v:g}"

def legend(ax, **kw):
    from matplotlib.lines import Line2D
    h = [Line2D([], [], marker=MARK[a], color=COL[a], ls="", ms=5, mec="white", mew=0.6, label=a) for a in ORDER]
    ax.legend(handles=h, frameon=False, ncol=3, handletextpad=0.2, columnspacing=1.0, **kw)

# ---------------- Figure 2: testbed ----------------
tb = load(ROOT / "results/testbed_validation/per_site.csv")
tb_order = ["compliant.test", "leaky.test", "prefcenter.test", "optout.test"]
tb = sorted(tb, key=lambda r: tb_order.index(r["site"]))
fig, ax = plt.subplots(figsize=(3.35, 1.55))
h = 0.25
xmax = 36
for i, r in enumerate(tb):
    for j, a in enumerate(ORDER):
        y = i + (j - 1) * (h + 0.03)
        v = r[a]
        if v > 0:
            ax.barh(y, v, height=h, color=COL[a], linewidth=0)
        else:  # zero: short stub in the series colour so the visit stays visible
            ax.plot([0, 0], [y - h / 2, y + h / 2], color=COL[a], lw=2.2, solid_capstyle="butt")
        ax.text(v + 0.6, y, fmt(v), va="center", ha="left", fontsize=6.5, color=TXT)
ax.set_yticks(range(len(tb)), [r["site"] for r in tb])
ax.invert_yaxis()
ax.set_xlim(0, xmax)
ax.set_xlabel("Tracker requests in the 20 s after the decision", fontsize=7)
ax.grid(axis="x", color=GRID, lw=0.5); ax.set_axisbelow(True)
ax.tick_params(axis="y", length=0)
legend(ax, loc="lower left", bbox_to_anchor=(-0.02, 1.0), fontsize=7)
fig.tight_layout(pad=0.3)
fig.savefig(OUT / "fig2_testbed.png", dpi=300)
plt.close(fig)

# ---------------- Figure 3: 30 OneTrust sites (one column, sqrt x-axis) ----------------
ot = load(ROOT / "results/onetrust_run1/per_site.csv")
fig, ax = plt.subplots(figsize=(3.35, 3.65))
off = {"reject": -0.22, "control": 0.0, "accept": 0.22}
for i, r in enumerate(ot):
    vals = [r[a] for a in ORDER]
    ax.plot([min(vals), max(vals)], [i, i], color="#cfcfcf", lw=0.8, zorder=1)
    for a in ORDER:
        ax.scatter(r[a], i + off[a], s=13, marker=MARK[a], color=COL[a], edgecolors="white",
                   linewidths=0.4, zorder=3, clip_on=False)
ax.set_xscale("function", functions=(np.sqrt, np.square))
ticks = [0, 1, 5, 10, 20, 40, 80]
ax.set_xticks(ticks, [str(t) for t in ticks])
ax.set_xlim(0, 88)
ax.set_yticks(range(len(ot)), [r["site"] for r in ot], fontsize=6.3)
ax.set_ylim(len(ot) - 0.5, -0.6)
ax.axvline(0, color="#999999", lw=0.6, zorder=0)
ax.grid(axis="x", color=GRID, lw=0.5); ax.set_axisbelow(True)
ax.tick_params(axis="y", length=0, pad=7)
ax.set_xlabel("Tracker requests after the decision (square-root axis)", fontsize=6.2)
legend(ax, loc="lower left", bbox_to_anchor=(-0.35, 1.0), fontsize=7)
fig.tight_layout(pad=0.3)
fig.savefig(OUT / "fig3_onetrust_sites.png", dpi=300)
plt.close(fig)
print("ok")

# ---------------- Figure 4: CMP comparison (one column) ----------------
import json
G = json.load(open(ROOT / "results/cmp_comparison.json"))[:3]
names = ["OneTrust", "Cookiebot", "CookieYes*"]
fig, (a1, a2) = plt.subplots(1, 2, figsize=(3.35, 1.75), gridspec_kw={"width_ratios": [1.15, 1]})
x = np.arange(3); w = 0.26
for i, arm in enumerate(ORDER):
    vals = [g[f"med_{arm}_trk"] for g in G]
    for xi, v in zip(x + (i - 1) * w, vals):
        if v > 0: a1.bar(xi, v, w - 0.03, color=COL[arm], linewidth=0)
        else: a1.plot([xi - (w - 0.03) / 2, xi + (w - 0.03) / 2], [0, 0], color=COL[arm], lw=2.2, solid_capstyle="butt")
        a1.text(xi, v + 0.5, fmt(v), ha="center", va="bottom", fontsize=5.3, color=TXT)
a1.set_xticks(x, names); a1.set_ylim(0, 29)
a1.set_title("Median tracker requests after decision", fontsize=6, color=TXT)
legend(a1, loc="upper left", bbox_to_anchor=(-0.04, 1.03), fontsize=5.0, markerscale=0.7)
S1 = [100 * g["sites_trackers_after_reject"] / g["usable"] for g in G]
S2 = [100 * g["sites_clean_opt_in"] / g["usable"] for g in G]
for xs, vals, c, lab in ((x - 0.17, S1, "#1b64be", "still tracking after reject"), (x + 0.17, S2, "#9dc8f7", "stop cleanly")):
    a2.bar(xs, vals, 0.3, color=c, linewidth=0, label=lab)
    for xi, v in zip(xs, vals): a2.text(xi, v + 1.5, f"{v:.0f}%", ha="center", va="bottom", fontsize=5.3, color=TXT)
a2.set_xticks(x, names); a2.set_ylim(0, 100)
a2.set_yticks([0, 25, 50, 75, 100], ["0", "25", "50", "75", "100%"])
a2.set_title("Share of usable sites", fontsize=6, color=TXT)
a2.legend(frameon=False, fontsize=5.3, loc="upper left", bbox_to_anchor=(-0.05, 1.02), handlelength=1, ncol=1)
for a in (a1, a2):
    a.tick_params(labelsize=5.0); a.grid(axis="y", color=GRID, lw=0.5); a.set_axisbelow(True); a.tick_params(axis="x", length=0)
fig.tight_layout(pad=0.3, w_pad=1.2)
fig.savefig(OUT / "fig4_cmp_comparison.png", dpi=300)
plt.close(fig)
print("ok4")
