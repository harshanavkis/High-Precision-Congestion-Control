#!/usr/bin/env python3
"""Plot the per-application E2E congestion figure (single panel).

Grouped bars in the paper's E2E-figure style (jigsaw-overall/
plot_benchmarks.py): one group per application plus a trailing geomean
group, one bar per background load, log y. Bar height is the across-seed
mean of the app's total replay-time slowdown vs. the uncongested run;
whiskers span the seed min-max. Only the geomean group (and the single
worst bar) carry ratio annotations.

Meant for the e2e_ sweep (run_apps.sh: compute cycles modeled at the
Vortex-ASIC clock), where app totals are END-TO-END times — per the
no-compute-no-app-results rule, do not use this figure with the
zero-compute app sweep. The incast/PFC story lives in fig_dct.

Usage: python3 experiments/plot_experiments.py [--dir simulation/mix/jigsaw]
       [--prefix e2e_] [--loads 30,50,70,90] [--out experiments/fig_congestion]
"""
import argparse
import glob
import os
import re
import statistics
import sys

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analyze import read_events, family_of

# ===== FONT AND STYLE SETTINGS (as in jigsaw-overall/plot_benchmarks.py) =====
FONT_SIZE = 10
FS = {
    'label': 20,
    'tick': 17,
    'legend': 16,
    'annotation': 15,
}
FIGURE_SIZE = (16.0, 3.8)

# seaborn pastel palette values (hardcoded so the sim env only needs
# numpy+matplotlib), same family as plot_benchmarks.py bar colors
LOAD_COLORS = {30: '#a1c9f4', 50: '#8de5a1', 70: '#ffb482', 90: '#ff9f9b'}
LOAD_HATCHES = {30: '', 50: '\\\\', 70: '//', 90: 'xx'}

plt.rcParams['mathtext.fontset'] = 'cm'
plt.rcParams['font.size'] = FONT_SIZE


def family_members(directory, family):
    """scenario names belonging to a family (seeded or not)"""
    out = []
    for p in glob.glob(os.path.join(directory, "exp_*_events.txt")):
        sc = re.match(r"^exp_(.*)_events\.txt$",
                      os.path.basename(p)).group(1)
        if family_of(sc) == family:
            out.append(sc)
    return sorted(out)


def app_total_slowdowns(directory, base, family):
    """{app: [per-seed slowdown of the app's TOTAL replay time]}"""
    base_tot = {}
    for k, d in base.items():
        base_tot[k[0]] = base_tot.get(k[0], 0) + d
    per_app = {}
    for sc in family_members(directory, family):
        ev = read_events(os.path.join(directory, "exp_%s_events.txt" % sc))
        tot = {}
        for k, d in ev.items():
            tot[k[0]] = tot.get(k[0], 0) + d
        for a in tot:
            per_app.setdefault(a, []).append(tot[a] / base_tot[a])
    if not per_app:
        sys.exit("no scenarios found for family %s" % family)
    return per_app


def gmean(vals):
    return float(np.exp(np.mean(np.log(np.asarray(vals)))))


def plot_app_bars(ax, directory, base, prefix, loads):
    per_load = {l: app_total_slowdowns(directory, base,
                                       '%sload%d' % (prefix, l))
                for l in loads}
    apps = sorted(per_load[loads[-1]],
                  key=lambda a: statistics.mean(per_load[loads[-1]][a]))
    groups = apps + ['geomean']
    x = np.arange(len(groups))
    bar_width = min(0.2, 0.85 / len(loads))

    tallest = (None, 0.0)  # (bar, value) of the single worst bar
    for i, l in enumerate(loads):
        means, lo, hi = [], [], []
        for a in apps:
            v = per_load[l][a]
            m = statistics.mean(v)
            means.append(m)
            lo.append(m - min(v))
            hi.append(max(v) - m)
        g = gmean([statistics.mean(per_load[l][a]) for a in apps])
        means.append(g)
        lo.append(0.0)
        hi.append(0.0)
        bars = ax.bar(x + (i - (len(loads) - 1) / 2.0) * bar_width, means,
                      bar_width, yerr=[lo, hi], label='%d%% load' % l,
                      color=LOAD_COLORS[l], hatch=LOAD_HATCHES[l],
                      edgecolor='black', linewidth=1,
                      error_kw=dict(elinewidth=1, capsize=2))
        # stagger annotation rows per load (as in plot_benchmarks.py) so
        # the four geomean ratios don't print on top of each other
        ax.annotate('%.2fx' % g,
                    xy=(bars[-1].get_x() + bars[-1].get_width() / 2, g),
                    xytext=(0, 3 + i * (FS['annotation'] + 4)),
                    textcoords='offset points',
                    ha='center', va='bottom', fontsize=FS['annotation'])
        if max(means[:-1]) > tallest[1]:
            j = means.index(max(means[:-1]))
            tallest = (bars[j], max(means[:-1]))
    ax.annotate('%.2fx' % tallest[1],
                xy=(tallest[0].get_x() + tallest[0].get_width() / 2,
                    tallest[1]),
                xytext=(0, 3), textcoords='offset points',
                ha='center', va='bottom', fontsize=FS['annotation'])

    ax.axhline(1.0, color='gray', linewidth=1, zorder=0)
    ax.axvline(len(apps) - 0.5, color='gray', linewidth=1,
               linestyle='--', alpha=0.7)
    ax.set_xticks(x)
    ax.set_xticklabels(groups, rotation=45, ha='right',
                       fontsize=FS['tick'])
    ax.tick_params(axis='y', labelsize=FS['tick'])
    ax.set_yscale('log')
    ax.set_ylim(bottom=0.9, top=max(tallest[1], 1.0) * 2.6)
    ax.set_ylabel('E2E slowdown', fontsize=FS['label'])
    ax.grid(True, alpha=0.3, axis='y', color='gray', linestyle='-')
    ax.set_axisbelow(True)
    ax.legend(loc='upper left', ncol=len(loads), frameon=True,
              fontsize=FS['legend'], columnspacing=1.2, handlelength=1.4)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="simulation/mix/jigsaw")
    ap.add_argument("--prefix", default="e2e_")
    ap.add_argument("--loads", default="30,50,70,90")
    ap.add_argument("--out", default="experiments/fig_congestion")
    args = ap.parse_args()

    loads = [int(l) for l in args.loads.split(",")]
    base = read_events(os.path.join(args.dir,
                                    "exp_%sload0_events.txt" % args.prefix))

    fig, ax = plt.subplots(figsize=FIGURE_SIZE)
    plot_app_bars(ax, args.dir, base, args.prefix, loads)
    plt.tight_layout()
    plt.savefig(args.out + ".png", dpi=300, bbox_inches='tight')
    plt.savefig(args.out + ".pdf", bbox_inches='tight')
    print("wrote %s.{png,pdf}" % args.out)


if __name__ == "__main__":
    main()
