#!/usr/bin/env python3
"""Plot the JigSaw congestion-experiment figure (two panels).

(a) per-event slowdown (median/p95/p99) vs. background load — statistics
    are computed per seed and drawn as the across-seed mean with min-max
    error bars;
(b) CDF of per-event slowdowns (pooled over seeds) for selected scenario
    families, incl. the PFC incast.

Style follows jigsaw-overall/plot_benchmarks.py (fonts, line/marker
conventions, dual png+pdf output).

Usage: python3 experiments/plot_experiments.py [--dir simulation/mix/jigsaw]
       [--loads 0,30,50,70,90] [--cdf load30,load90,incast]
       [--out experiments/fig_congestion]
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
from analyze import read_events, pct, family_of

# ===== FONT AND STYLE SETTINGS (as in jigsaw-overall/plot_benchmarks.py) =====
FONT_SIZE = 10
PERFORMANCE_FONT_SIZES = {
    'label': 20,
    'tick': 18,
    'legend': 14,
    'annotation': 18,
}
PANEL_FIGURE_SIZE = (10, 5)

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


def slowdowns(base, ev):
    return sorted(ev[k] / base[k] for k in ev if k in base and base[k] > 0)


def per_seed_slowdowns(directory, base, family):
    """[sorted slowdown list per seed/member]"""
    out = []
    for sc in family_members(directory, family):
        ev = read_events(os.path.join(directory, "exp_%s_events.txt" % sc))
        out.append(slowdowns(base, ev))
    if not out:
        sys.exit("no scenarios found for family %s" % family)
    return out


KIND_NAMES = {0: 'bulk H2D', 1: 'bulk D2H', 2: 'bundle (MMIO)'}
KIND_COLORS = {0: 'tab:blue', 1: 'tab:green', 2: 'tab:red'}
KIND_MARKERS = {0: 'o', 1: 's', 2: '^'}


def read_event_kinds(path):
    """{(app, run, event): kind} — kind: 0=BULK_H2D 1=BULK_D2H 2=BUNDLE"""
    out = {}
    with open(path) as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            p = line.split()
            out[(p[0], int(p[1]), int(p[2]))] = int(p[3])
    return out


def per_seed_class_slowdowns(directory, base, kinds, family):
    """[{kind: sorted slowdown list} per seed/member]"""
    out = []
    for sc in family_members(directory, family):
        ev = read_events(os.path.join(directory, "exp_%s_events.txt" % sc))
        by_kind = {}
        for k in ev:
            if k in base and base[k] > 0:
                by_kind.setdefault(kinds[k], []).append(ev[k] / base[k])
        out.append({kd: sorted(v) for kd, v in by_kind.items()})
    return out


def style_axis(ax, fs):
    ax.tick_params(axis='both', labelsize=fs['tick'])
    ax.grid(True, which='both', linestyle=':', linewidth=0.8, alpha=0.6)


def app_total_slowdowns(directory, base, family):
    """{app: mean-across-seeds slowdown of the app's TOTAL replay time}.

    Total time weights every application equally (the event-level pooled
    percentiles are dominated by whichever app has the most events)."""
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
    return {a: statistics.mean(v) for a, v in per_app.items()}


def plot_app_sweep(ax, directory, base, loads, fs):
    """Per-application total-communication-time slowdown vs. load:
    geomean across the 20 apps, min-max band, worst app dashed."""
    per_load = {l: app_total_slowdowns(directory, base, 'load%d' % l)
                for l in loads}
    apps = sorted(per_load[loads[-1]])
    geo, lo, hi = [], [], []
    for l in loads:
        vals = np.array([per_load[l][a] for a in apps])
        geo.append(float(np.exp(np.mean(np.log(vals)))))
        lo.append(float(vals.min()))
        hi.append(float(vals.max()))
    x = range(len(loads))
    ax.fill_between(x, lo, hi, color='tab:blue', alpha=0.15,
                    label='min–max across apps')
    ax.plot(x, geo, label='geomean across apps',
            color='tab:blue', linestyle='-', marker='o', markersize=12,
            linewidth=2, markeredgecolor='k', alpha=0.9)
    worst = max(per_load[loads[-1]], key=per_load[loads[-1]].get)
    ax.plot(x, [per_load[l][worst] for l in loads], label=worst,
            color='tab:red', linestyle='--', marker='^', markersize=12,
            linewidth=2, markeredgecolor='k', alpha=0.9)
    ax.set_xticks(list(x))
    ax.set_xticklabels(['%d%%' % l for l in loads])
    ax.set_xlabel('Background load', fontsize=fs['label'])
    ax.set_ylabel('Comm. time slowdown', fontsize=fs['label'])
    ax.set_yscale('log')
    style_axis(ax, fs)
    ax.legend(loc='upper left', frameon=True, fontsize=fs['legend'])


def plot_load_sweep(ax, directory, base, loads, fs):
    series = [
        ('median', lambda s: statistics.median(s), 'tab:blue', 'o'),
        ('p95',    lambda s: pct(s, 0.95),         'tab:orange', 's'),
        ('p99',    lambda s: pct(s, 0.99),         'tab:red', '^'),
    ]
    per_load = {l: per_seed_slowdowns(directory, base, 'load%d' % l)
                for l in loads}
    for name, f, color, marker in series:
        means, lo, hi = [], [], []
        for l in loads:
            vals = [f(s) for s in per_load[l]]
            m = statistics.mean(vals)
            means.append(m)
            lo.append(m - min(vals))
            hi.append(max(vals) - m)
        ax.errorbar(range(len(loads)), means, yerr=[lo, hi], label=name,
                    color=color, linestyle='-', marker=marker, markersize=12,
                    linewidth=2, markeredgecolor='k', alpha=0.9,
                    capsize=5, capthick=2)
    ax.set_xticks(range(len(loads)))
    ax.set_xticklabels(['%d%%' % l for l in loads])
    ax.set_xlabel('Background load', fontsize=fs['label'])
    ax.set_ylabel('Event slowdown', fontsize=fs['label'])
    ax.set_yscale('log')
    style_axis(ax, fs)
    ax.legend(loc='upper left', frameon=True, fontsize=fs['legend'])


def plot_cdf(ax, directory, base, families, fs):
    colors = {'load30': 'tab:blue', 'load50': 'tab:cyan',
              'load70': 'tab:orange', 'load90': 'tab:purple',
              'incast': 'tab:red'}
    labels = {'incast': 'incast (PFC)'}
    for fam in families:
        pooled = sorted(sum(per_seed_slowdowns(directory, base, fam), []))
        y = np.arange(1, len(pooled) + 1) / len(pooled)
        ax.plot(pooled, y,
                label=labels.get(fam, fam.replace('load', 'load ') + '%'),
                color=colors.get(fam, 'gray'), linewidth=2, alpha=0.9)
    ax.set_xscale('log')
    ax.set_xlabel('Event slowdown', fontsize=fs['label'])
    ax.set_ylabel('CDF', fontsize=fs['label'])
    ax.set_ylim(0, 1.02)
    style_axis(ax, fs)
    ax.legend(loc='lower right', frameon=True, fontsize=fs['legend'])


def plot_class_sweep(ax, directory, base, kinds, loads, fs):
    """Per-event-class slowdown vs. load: the two congestion mechanisms.

    Bulk transfers (many-packet flows: ECN/DCQCN throttling + queueing)
    vs. bundle round trips (64 B MMIO triggers: pure queueing latency).
    Median solid, p99 dashed; across-seed mean with min-max error bars."""
    per_load = {l: per_seed_class_slowdowns(directory, base, kinds,
                                            'load%d' % l) for l in loads}
    for kind in sorted(KIND_NAMES):
        for stat, f, ls in [('median', statistics.median, '-'),
                            ('p99', lambda v: pct(v, 0.99), '--')]:
            means, lo, hi = [], [], []
            for l in loads:
                vals = [f(seed[kind]) for seed in per_load[l] if kind in seed]
                m = statistics.mean(vals)
                means.append(m)
                lo.append(m - min(vals))
                hi.append(max(vals) - m)
            ax.errorbar(range(len(loads)), means, yerr=[lo, hi],
                        label='%s %s' % (KIND_NAMES[kind], stat),
                        color=KIND_COLORS[kind], linestyle=ls,
                        marker=KIND_MARKERS[kind], markersize=10,
                        linewidth=2, markeredgecolor='k', alpha=0.9,
                        capsize=4, capthick=1.5)
    ax.set_xticks(range(len(loads)))
    ax.set_xticklabels(['%d%%' % l for l in loads])
    ax.set_xlabel('Background load', fontsize=fs['label'])
    ax.set_ylabel('Event slowdown', fontsize=fs['label'])
    ax.set_yscale('log')
    style_axis(ax, fs)
    ax.legend(loc='upper left', frameon=True, fontsize=fs['legend'] - 2,
              ncol=2, columnspacing=0.8)


def plot_class_cdf(ax, directory, base, kinds, families, fs):
    """Pooled per-class slowdown CDFs (solid: first family, dashed: second)."""
    styles = ['-', '--']
    for fam, ls in zip(families, styles):
        pooled = {}
        for seed in per_seed_class_slowdowns(directory, base, kinds, fam):
            for kd, v in seed.items():
                pooled.setdefault(kd, []).extend(v)
        for kind in sorted(KIND_NAMES):
            vals = sorted(pooled.get(kind, []))
            if not vals:
                continue
            y = np.arange(1, len(vals) + 1) / len(vals)
            label = KIND_NAMES[kind] if ls == '-' else None
            ax.plot(vals, y, label=label, color=KIND_COLORS[kind],
                    linestyle=ls, linewidth=2, alpha=0.9)
    ax.set_xscale('log')
    ax.set_xlabel('Event slowdown', fontsize=fs['label'])
    ax.set_ylabel('CDF', fontsize=fs['label'])
    ax.set_ylim(0, 1.02)
    style_axis(ax, fs)
    ax.legend(loc='lower right', frameon=True, fontsize=fs['legend'],
              title='solid: %s, dashed: %s' % tuple(
                  f.replace('load', 'load ') + ('%' if f.startswith('load') else '')
                  for f in families),
              title_fontsize=fs['legend'] - 2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default="simulation/mix/jigsaw")
    ap.add_argument("--loads", default="0,30,50,70,90")
    ap.add_argument("--cdf", default="load30,load90,incast")
    ap.add_argument("--out", default="experiments/fig_congestion")
    args = ap.parse_args()

    loads = [int(l) for l in args.loads.split(",")]
    base = read_events(os.path.join(args.dir, "exp_load0_events.txt"))

    fs = PERFORMANCE_FONT_SIZES

    # event-level percentiles variant
    fig, (ax_a, ax_b) = plt.subplots(
        1, 2, figsize=(2 * PANEL_FIGURE_SIZE[0], PANEL_FIGURE_SIZE[1]))
    plot_load_sweep(ax_a, args.dir, base, loads, fs)
    plot_cdf(ax_b, args.dir, base, args.cdf.split(","), fs)
    ax_a.set_title('(a) Event slowdown vs. background load', fontsize=fs['annotation'])
    ax_b.set_title('(b) Event slowdown distribution', fontsize=fs['annotation'])
    plt.tight_layout()
    plt.savefig(args.out + ".png", dpi=300, bbox_inches='tight')
    plt.savefig(args.out + ".pdf", bbox_inches='tight')
    print("wrote %s.{png,pdf}" % args.out)
    plt.close(fig)

    # per-application total-communication-time variant (each app weighted
    # equally; the pooled event percentiles are dominated by the app with
    # the most trace events)
    fig, (ax_a, ax_b) = plt.subplots(
        1, 2, figsize=(2 * PANEL_FIGURE_SIZE[0], PANEL_FIGURE_SIZE[1]))
    plot_app_sweep(ax_a, args.dir, base, [l for l in loads if l > 0], fs)
    plot_cdf(ax_b, args.dir, base, args.cdf.split(","), fs)
    ax_a.set_title('(a) Per-app comm. slowdown vs. load', fontsize=fs['annotation'])
    ax_b.set_title('(b) Event slowdown distribution', fontsize=fs['annotation'])
    plt.tight_layout()
    plt.savefig(args.out + "_apps.png", dpi=300, bbox_inches='tight')
    plt.savefig(args.out + "_apps.pdf", bbox_inches='tight')
    print("wrote %s_apps.{png,pdf}" % args.out)
    plt.close(fig)

    # per-event-class variant: separates the two congestion mechanisms
    # (bulk transfers = ECN/DCQCN-throttled many-packet flows; bundles =
    # 64 B MMIO round trips suffering pure queueing latency)
    kinds = read_event_kinds(os.path.join(args.dir, "exp_load0_events.txt"))
    fig, (ax_a, ax_b) = plt.subplots(
        1, 2, figsize=(2 * PANEL_FIGURE_SIZE[0], PANEL_FIGURE_SIZE[1]))
    plot_class_sweep(ax_a, args.dir, base, kinds,
                     [l for l in loads if l > 0], fs)
    plot_class_cdf(ax_b, args.dir, base, kinds, ['load90', 'incast'], fs)
    ax_a.set_title('(a) Slowdown by event class vs. load',
                   fontsize=fs['annotation'])
    ax_b.set_title('(b) Event-class slowdown distribution',
                   fontsize=fs['annotation'])
    plt.tight_layout()
    plt.savefig(args.out + "_classes.png", dpi=300, bbox_inches='tight')
    plt.savefig(args.out + "_classes.pdf", bbox_inches='tight')
    print("wrote %s_classes.{png,pdf}" % args.out)


if __name__ == "__main__":
    main()
