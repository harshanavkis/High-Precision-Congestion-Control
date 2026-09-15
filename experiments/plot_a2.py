#!/usr/bin/env python3
"""Plot the A.2 topology comparison: 1-switch vs. k=4 fat-tree
(3-tier cross-pod), idle fabric, compute at the ASIC clock.

House style (jigsaw-overall/plot_benchmarks.py): absolute execution
times on log y, grouped pastel black-edged hatched bars, apps sorted by
1-switch time descending + trailing geomean group, ratio-vs-1-switch
annotations above the fat-tree bars (rotated 90), "(Lower is better)"
centered above in navy bold.

Usage: python3 experiments/plot_a2.py [--dir simulation/mix/jigsaw]
       [--out experiments/fig_a2_topology]
"""
import argparse
import os
import statistics
import sys

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analyze_a2 import app_totals, gmean

FONT_SIZE = 10
FS = {
    'label': 16,
    'tick': 16,
    'legend': 15,
    'annotation': 11,
}
FIGURE_SIZE = (16.0, 3.5)

# app order of the paper's E2E figures (jigsaw-overall
# E2E_App_Performance*), so readers map apps across figures
APP_ORDER = ['lbm', 'blackscholes', 'transpose', 'nearn', 'stencil',
             'vecadd', 'sgemm3', 'bfs', 'kmeans', 'dotproduct',
             'sgemm2', 'guassian', 'sgemm', 'saxpy', 'spmv', 'conv3',
             'sfilter', 'psort', 'psum']

SERIES = [
    ("a2_1sw", "1-switch", '#a1c9f4', ''),
    ("e2e_load0", "fat-tree (3-tier cross-pod)", '#8de5a1', '\\\\'),
]

plt.rcParams['mathtext.fontset'] = 'cm'
plt.rcParams['font.size'] = FONT_SIZE


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="simulation/mix/jigsaw")
    ap.add_argument("--out", default="experiments/fig_a2_topology")
    args = ap.parse_args()

    totals = {sc: app_totals(os.path.join(args.dir,
                                          "exp_%s_events.txt" % sc))
              for sc, _l, _c, _h in SERIES}
    base = totals[SERIES[0][0]]
    present = set.intersection(*[set(t) for t in totals.values()])
    apps = [a for a in APP_ORDER if a in present]
    groups = apps + ['geomean']
    x = np.arange(len(groups))
    bar_width = 0.34

    fig, ax = plt.subplots(figsize=FIGURE_SIZE)
    top = 0.0
    for i, (sc, label, color, hatch) in enumerate(SERIES):
        vals = [totals[sc][a] for a in apps]
        vals.append(gmean(vals))
        bars = ax.bar(x + (i - (len(SERIES) - 1) / 2.0) * bar_width, vals,
                      bar_width, label=label, color=color, hatch=hatch,
                      edgecolor='black', linewidth=1)
        top = max(top, max(vals))
        if sc == SERIES[0][0]:
            continue
        ratios = [totals[sc][a] / base[a] for a in apps]
        ratios.append(gmean(ratios))
        for bar, v, r in zip(bars, vals, ratios):
            ax.annotate('%.2fx' % r,
                        xy=(bar.get_x() + bar.get_width() / 2, v),
                        xytext=(0, 3), textcoords='offset points',
                        ha='center', va='bottom', rotation=90,
                        fontsize=FS['annotation'])

    ax.axvline(len(apps) - 0.5, color='gray', linewidth=1,
               linestyle='--', alpha=0.7)
    ax.set_xlim(-0.6, len(groups) - 0.4)
    ax.set_xticks(x)
    # The Vortex suite spells this app 'guassian'; fix the label only.
    ax.set_xticklabels([{'guassian': 'gaussian'}.get(g, g) for g in groups],
                       rotation=45, ha='right', fontsize=FS['tick'])
    ax.tick_params(axis='y', labelsize=FS['tick'])
    ax.set_yscale('log')
    ax.set_ylim(top=top * 16.0)  # headroom: annotations must clear the legend
    ax.set_ylabel('Execution Time [us]', fontsize=FS['label'])
    ax.grid(True, alpha=0.3, axis='y', color='gray', linestyle='-')
    ax.set_axisbelow(True)
    ax.legend(loc='upper right', ncol=1, frameon=True,
              fontsize=FS['legend'], columnspacing=1.0, handlelength=1.3)
    ax.text(0.5, 0.97, '(Lower is better ↓)', transform=ax.transAxes,
            ha='center', va='top', fontsize=FS['legend'],
            color='navy', fontweight='bold')

    plt.tight_layout()
    plt.savefig(args.out + ".png", dpi=300, bbox_inches='tight')
    plt.savefig(args.out + ".pdf", bbox_inches='tight')
    print("wrote %s.{png,pdf}" % args.out)


if __name__ == "__main__":
    main()
