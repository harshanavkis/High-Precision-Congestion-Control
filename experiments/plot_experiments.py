#!/usr/bin/env python3
"""Plot the per-application congestion figures, in the paper's house
style (jigsaw-overall/plot_benchmarks.py: pastel black-edged hatched
bars, log y, rotated ratio annotations, "Lower is better").

Bars are slowdowns vs. the same sweep's uncongested run — the
uncongested reference is the 1.0 line (user decision Jul 23; the
baseline is NOT a bar series). One group per app + trailing geomean
group, one bar per background load, seed min-max whiskers; rotated
ratio annotations on the geomean group and the single worst bar.

Two variants over the same layout (the pair visualizes the compute-
dilution argument):
  fig_congestion_comm  zero-compute sweep  -> "Comm. slowdown"
  fig_congestion       e2e_ sweep          -> "E2E slowdown"

Usage: python3 experiments/plot_experiments.py [--dir simulation/mix/jigsaw]
       [--loads 30,50,70,90]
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

# ===== FONT AND STYLE SETTINGS (plot_benchmarks.py plot_app_performance) =====
FONT_SIZE = 10
FS = {
    'label': 16,
    'tick': 16,
    'legend': 15,
    'annotation': 12,
}
FIGURE_SIZE = (16.0, 4.0)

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


# app order of the paper's E2E figures (jigsaw-overall
# E2E_App_Performance*), so readers map apps across figures
APP_ORDER = ['lbm', 'blackscholes', 'transpose', 'nearn', 'stencil',
             'vecadd', 'sgemm3', 'bfs', 'kmeans', 'dotproduct',
             'sgemm2', 'guassian', 'sgemm', 'saxpy', 'spmv', 'conv3',
             'sfilter', 'psort', 'psum']

# not part of the paper's benchmark suite (the paper's 19 apps)
EXCLUDE_APPS = {'oclprintf'}


def plot_app_bars(ax, directory, base, prefix, loads, ylabel):
    per_load = {l: app_total_slowdowns(directory, base,
                                       '%sload%d' % (prefix, l))
                for l in loads}
    present = {a for a in per_load[loads[-1]] if a not in EXCLUDE_APPS}
    apps = [a for a in APP_ORDER if a in present]
    groups = apps + ['geomean']
    x = np.arange(len(groups))
    bar_width = min(0.2, 0.85 / len(loads))

    tallest = (None, 0.0)  # (bar, value) of the single worst bar
    geo = {}
    for i, l in enumerate(loads):
        means, lo, hi = [], [], []
        for a in apps:
            v = per_load[l][a]
            m = statistics.mean(v)
            means.append(m)
            lo.append(m - min(v))
            hi.append(max(v) - m)
        g = gmean([statistics.mean(per_load[l][a]) for a in apps])
        geo[l] = g
        means.append(g)
        lo.append(0.0)
        hi.append(0.0)
        bars = ax.bar(x + (i - (len(loads) - 1) / 2.0) * bar_width, means,
                      bar_width, yerr=[lo, hi], label='%d%% load' % l,
                      color=LOAD_COLORS[l], hatch=LOAD_HATCHES[l],
                      edgecolor='black', linewidth=1,
                      error_kw=dict(elinewidth=1, capsize=2))
        # geomean ratio above its own bar, rotated 90
        ax.annotate('%.2fx' % geo[l],
                    xy=(bars[-1].get_x() + bars[-1].get_width() / 2,
                        geo[l]),
                    xytext=(0, 4), textcoords='offset points',
                    ha='center', va='bottom', rotation=90,
                    fontsize=FS['annotation'])
        if max(means[:-1]) > tallest[1]:
            j = means.index(max(means[:-1]))
            tallest = (bars[j], max(means[:-1]))
    ax.annotate('%.2fx' % tallest[1],
                xy=(tallest[0].get_x() + tallest[0].get_width() / 2,
                    tallest[1]),
                xytext=(0, 3), textcoords='offset points',
                ha='center', va='bottom', rotation=90,
                fontsize=FS['annotation'])
    # house direction label (plot_benchmarks.py): centered above the
    # axes, navy, bold
    ax.text(0.5, 1.0, '(Lower is better ↓)', transform=ax.transAxes,
            ha='center', va='bottom', fontsize=FS['legend'],
            color='navy', fontweight='bold', clip_on=False)

    # uncongested reference: the 1.0 line (NOT a bar series)
    ax.set_xlim(-0.6, len(groups) - 0.1)
    ax.axhline(1.0, color='gray', linewidth=1, zorder=0)
    ax.axvline(len(apps) - 0.5, color='gray', linewidth=1,
               linestyle='--', alpha=0.7)
    ax.set_xticks(x)
    ax.set_xticklabels(groups, rotation=45, ha='right',
                       fontsize=FS['tick'])
    ax.tick_params(axis='y', labelsize=FS['tick'])
    ax.set_yscale('log')
    ax.set_ylim(bottom=0.9, top=max(tallest[1], 1.0) * 3.6)
    ax.set_ylabel(ylabel, fontsize=FS['label'])
    ax.grid(True, alpha=0.3, axis='y', color='gray', linestyle='-')
    ax.set_axisbelow(True)
    ax.legend(loc='upper left', ncol=len(loads), frameon=True,
              fontsize=FS['legend'], columnspacing=1.2, handlelength=1.4)


# The per-app congestion story is a PAIR of single-panel figures over the
# same apps/x-axis: the communication component alone (zero-compute
# sweep) and true end-to-end (e2e_ sweep, compute at the ASIC clock) —
# side by side they visualize the compute-dilution argument.
VARIANTS = [
    ('', 'Comm. slowdown', 'experiments/fig_congestion_comm'),
    ('e2e_', 'E2E slowdown', 'experiments/fig_congestion'),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="simulation/mix/jigsaw")
    ap.add_argument("--loads", default="30,50,70,90")
    args = ap.parse_args()

    loads = [int(l) for l in args.loads.split(",")]
    for prefix, ylabel, out in VARIANTS:
        base_path = os.path.join(args.dir,
                                 "exp_%sload0_events.txt" % prefix)
        if not os.path.exists(base_path):
            print("skip %s (no %s)" % (out, os.path.basename(base_path)))
            continue
        base = read_events(base_path)
        fig, ax = plt.subplots(figsize=FIGURE_SIZE)
        plot_app_bars(ax, args.dir, base, prefix, loads, ylabel)
        plt.tight_layout()
        plt.savefig(out + ".png", dpi=300, bbox_inches='tight')
        plt.savefig(out + ".pdf", bbox_inches='tight')
        print("wrote %s.{png,pdf}" % out)
        plt.close(fig)


if __name__ == "__main__":
    main()
