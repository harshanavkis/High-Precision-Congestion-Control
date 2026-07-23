# JigSaw congestion experiments

Fat-tree load sweep + incast (PFC pressure) for JigSaw's device-interaction
traffic, all normalized against the same scenario family's uncongested
fat-tree run (`*load0`).

**Three experiments share the harness:**

1. **DCT benchmark (paper figure `fig_dct` — the per-OPERATION result).**
   Synthetic operation classes, all endpoint costs 0, so every measured
   slowdown is pure network; see "DCT benchmark" below.
2. **Per-app E2E sweep (paper figure `fig_congestion` — the per-APP
   result).** The 20 Vortex traces WITH their compute cycles modeled at
   the Vortex-ASIC clock, so per-app slowdowns are end-to-end numbers;
   see "Per-app E2E sweep" below.
3. **Zero-compute app-trace replay (SUPPORTING only, run first
   historically).** NOT presented as per-application results (apps
   without their compute would be misleading); retained as (i)
   correctness-under-congestion evidence on a realistic event mix and
   (ii) a cross-check that the DCT curves generalize to real event
   sequences.

```
nix-shell --run "experiments/run_dct.sh 30 50 70 90"          # DCT campaign
python3 experiments/analyze_dct.py                            # DCT tables
python3 experiments/plot_dct.py                               # -> fig_dct (paper)

nix-shell --run "experiments/run_apps.sh 30 50 70 90"         # per-app E2E campaign
python3 experiments/analyze.py --prefix e2e_ --bg-end 2.9     # tables + guard
python3 experiments/plot_experiments.py                       # -> fig_congestion (paper)

nix-shell --run "experiments/run_experiments.sh 30 50 70 90"  # zero-compute replay
python3 experiments/analyze.py                                # supporting tables
```

## DCT benchmark: DMA Completion Time (primary)

**Metric.** DCT — the device-operation analog of flow completion time:
the time from the FIRST MMIO setup write of one device operation to the
delivery of its completing status-poll response. Every sample therefore
includes the operation's MMIO control round trips (setup writes,
doorbell/trigger, status polls) — the dependent chain is what
distinguishes a DCT from a bare flow. **DCT slowdown** = DCT under load /
DCT of the same operation on the uncongested fabric — exactly the
FCT-slowdown convention of the DCQCN/HPCC lineage (HPCC SIGCOMM'19;
ConWeave SIGCOMM'23 reports avg+p99 FCT slowdown by flow-size bucket on
this same simulator) and the RPC-completion slowdown of Homa
[SIGCOMM'18], whose request→response chain is the closest analog to our
setup→DMA→poll operations.

**Operation classes.** `mmio` (setup + trigger + poll, no payload — pure
register-access/doorbell round trips), `h2d_<S>` and `d2h_<S>` DMA for
S ∈ {4K, 16K, 64K, 256K, 1M} (1 MiB = the guest driver's chunk cap).
50 repetitions per class; the trace interleaves classes round-robin
(one "rep" app = one event of every class) so every class samples all
congestion phases; ×3 runs ×3 seeds ⇒ 450 samples per class per load.
Being synthetic, the benchmark has no compute by definition — nothing is
removed from an application — and the zero-endpoint-cost modeling is
exact, not an approximation.

**Scenarios.** Identical topology/placement/loads/seeds to the app-trace
replay (below), with longer background windows (loads `-t 0.5`, incasts
`-d 0.8`) so every measured operation completes inside steady-state
congestion — `analyze_dct.py` verifies this and warns otherwise. The
periodic incast replays the battery 12× (vs. 3× elsewhere): per-class
tail percentiles need dense sampling (600 samples/class), and the
analyzers join the baseline by (rep, event) — exact because the idle
fabric is deterministic — so extra replays need no matching baseline
runs.

**Figure (`plot_dct.py` → `fig_dct`).** (a) "H2D slowdown under
constant load" vs. size (mmio at the 64 B position), (b) "D2H slowdown
under constant load" — median solid, p99 dashed, one color per load,
the standard FCT-slowdown presentation. (c) "DCT slowdown under
periodic incast" as a FULL PER-CLASS CDF split: one curve per operation
class (color = size, solid = H2D, dashed = D2H, mmio black). The 90 %
load curve is deliberately NOT overlaid on (c): the two scenarios
differ in kind — persistent distributed load vs. intermittent localized
bursts (~33 % duty at one ToR) — so a same-axes comparison would invite
an apples-to-oranges read; the cross-comparison lives in the text with
its duty-cycle qualifier.

*Why lines for (a)/(b) but a CDF for (c) (presentation rationale,
paper text).* A CDF earns its place when the distribution's SHAPE
carries the finding. Under the incast the per-op distributions are
bimodal — an untouched mass at 1.0 plus a burst-stall tail — and only
a CDF shows that two-regime structure; summary percentiles would smear
it away. Under the background-load sweep the distributions are smooth
and unimodal with a stretched tail; their story is the TRENDS — how
median and p99 move with operation size and load — which the
percentile-vs-size lines show on two axes at once (size on x, load as
color, statistic as line style). CDFs there would force giving up a
dimension (one CDF per class × load = 24 curves per direction; fixing
one load loses the sweep; faceting by load turns 2 panels into 8) and
would hide the at-a-glance readings (throttling tax grows with size;
U-shaped tail). This split also follows the community convention the
DCQCN/HPCC-lineage reviewers expect: percentile-vs-size(-bucket) plots
for load sweeps, CDFs reserved for scenario comparisons where the
distribution shape is the result. (If distribution shape for the sweep
is ever needed, a supplementary per-class CDF at 90 % load can be
generated from existing data — no new simulation.)

### DCT results (paper text source; campaign Jul 22–23 2026)

**Baseline (idle cross-pod 3-tier fabric).** mmio ping 24.4 µs; H2D
24.9 → 111.6 µs (4K → 1M, wire serialization + control RTTs); D2H hides
under the poll chain up to 64K (24.4 µs), 1M = 99.7 µs. Perfectly
deterministic (min = max) on the idle fabric.

**Load sweep (WebSearch 30–90 %, 3 seeds, 450 samples/class/load).**
- **MMIO ping: median ≤ 1.18× at up to 90 % load** (1.01/1.03/1.04/1.18);
  p99 4.3 → 8.4× (absolute ≤ 0.2 ms). Register accesses ride single
  packets — they see per-packet queueing only, never throttling.
- Small DMA (≤ 64K): medians ≤ 1.19× at 90 %.
- 1 MiB DMA: median 1.35 → 1.98×, p99 11 → 21× — many-packet flows
  absorb shared-queue occupancy plus DCQCN rate control, the same
  elephant-flow tax any RDMA tenant pays (compare HPCC-style FCT
  slowdown for large flows).
- Tail shape: the p99 ratio is U-shaped in size — small ops divide a
  fixed per-packet queueing delay by a tiny idle DCT, 1 MiB ops pay
  throttling, mid sizes (64K) sit between the two mechanisms.
- Pooled: median 1.06/1.19/1.35/1.44×, p99 ≈ 11–12×; PFC essentially
  silent (0/0/17/32 pause frames).

**Periodic incast (12 × 4 MiB every 12 ms into the device's ToR; 48 MiB
burst > 32 MB shared buffer ⇒ PFC engages, 144 pauses; ~4 ms drain +
~8 ms gap; battery replayed 12× ⇒ 600 samples/class).** Median 1.00 in
EVERY class; pooled p95 1.31, p99 4.7×. The worst per-class tails are
mmio p99 16.6× (≈ 0.4 ms) and h2d_1M p99 10× (≈ 1.1 ms) — always a
fraction of one burst drain. The classic incast is *absorbed*; notably,
a steady 90 % background hurts the tail MORE than this periodic incast
(pooled p99 12.3× vs 4.7×) — with the duty-cycle qualifier: the
persistent load exposes every op on every hop all the time, while the
incast exposes ~a third of the timeline at one switch; per incident the
incast stall is far larger (ms-scale vs tens–hundreds of µs).

**Reading panel (c) — the per-class incast CDFs (paper text).** Every
curve is bimodal: a flat mass at exactly 1.0 (ops that ran in the
gaps) and a thin tail (ops overlapping a burst). Three structures:
- *Exposure grows with op duration, damage does not.* The probability
  of being affected at all scales with the op's temporal cross-section
  — 22 % of 24 µs mmio pings touch congestion vs 58 % of ~112 µs 1 MiB
  H2D ops — but the stall MAGNITUDE is set by pause timing (how much
  of the drain remains), not by op size: absolute tails are 0.4–1.1 ms
  across all classes. That is why the size split matters for the
  CDF shapes yet the y-axis ratios shrink as the idle baseline grows.
- *Direction asymmetry.* PFC pauses stop traffic flowing INTO the
  victim ToR (agg→edge, toward the device); the reverse direction is
  never paused. H2D payload bytes cross the paused direction — h2d_1M
  p99 10× — while D2H payloads travel the safe direction: d2h_1M is
  "touched" often (44 %, its single-packet trigger/poll-request legs
  are exposed) but barely delayed (p99 1.1×).
- *Convergence note (internal).* The earlier 150-sample run showed
  h2d_256K p99 24.6× — the documented small-sample lottery; at 600
  samples/class that class converges to 4.7× and the true tail
  ranking (mmio, h2d_1M) emerges. Quote only the dense-run numbers.

**DCQCN vs. PFC — their roles in these results (paper text).** The two
are layers of one lossless-RoCE deployment, not alternatives, and both
are always on in our runs. DCQCN is the end-to-end control acting over
round-trip timescales: the load sweep is DCQCN *succeeding* (queues
short, small-op medians ~1.0, PFC dormant). PFC is the hop-by-hop
last-resort backstop for the one case no end-to-end loop can catch: a
synchronized burst that fills the buffer in less than a feedback
round trip — which is precisely what the buffer-exceeding incast
constructs (a smaller 8 × 1 MiB incast is absorbed by buffer+ECN with
zero pauses). Removing PFC while keeping DCQCN (lossy fabric) would
turn pause stalls into drops, and with this NIC generation's go-back-N
recovery that is strictly worse; drop-based operation only becomes
attractive with selective-repeat transports (IRN, Ultra Ethernet) —
see the transport-attribution paragraph below. Note PFC pauses are per
(ingress link, priority class), not per flow: the switch never
"prefers" the incast over JigSaw — the incast senders are paused too;
JigSaw suffers only because it shares the priority class, which is
exactly why traffic-class isolation is the standard mitigation.

**Saturating storm (4 ms period ⇒ aggregate demand ≈ link rate, 0.79 s,
484k pause frames).** A wire blackout, reported as a blackout bound —
NOT percentiles: only 118/1650 ops (0.6 % of idle throughput) complete
while the storm lasts; single ops stall up to 28.5 ms (≈ 1170× the idle
mmio DCT); the whole battery stretches 12.4×. (Per-op percentiles would
mostly measure the post-storm quiet fabric — the analyze_dct.py
steady-state guard flags exactly this; the same artifact retroactively
invalidates the old app-trace incast percentiles, where 817/1152 events
finished after the storm.)

**Correctness.** Every operation in every scenario — loads, periodic
incast, saturating storm — completes with its dependencies intact, in
order. Congestion delays; it never reorders or drops.

**Takeaway.** *The operations that define JigSaw's latency floor — MMIO
register accesses and small DMA — keep near-idle medians even at 90 %
background load on a shared 3-tier fabric; only MiB-scale transfers pay
the elephant-flow tax every RDMA tenant pays (≤ 2× median, ~20× p99).
PFC touches JigSaw only under deliberately pathological incast:
periodic buffer-overflowing bursts cost ms-scale stalls to the few
overlapping ops, and only a sustained line-rate storm blacks out the
path — stalling operations, never corrupting them.*

**Attributing the tails to the transport (paper text).** The class
split separates three mechanisms that attribute differently:
- *Small-op latency tails* (mmio p99 4–8×) are shared-queue queueing
  behind bulk flows — not RoCE-specific, but exactly the tail the
  post-DCQCN transport generation attacks (HPCC-class high-precision
  CC keeps queues near-empty; Homa/NDP/EQDS-style receiver-driven
  schemes prioritize short messages). Deployments can also shrink it
  today, with no new transport: isolate JigSaw's control traffic in
  its own RoCE traffic class (standard practice).
- *The bulk-transfer tax* (1 MiB median 1.4–2×) is bandwidth sharing
  on a loaded fabric — fundamental to ANY transport (max-min
  fairness); better CC trims the tail but not the median. Do NOT claim
  a transport swap removes this; it is small in absolute terms and
  diluted by compute end-to-end.
- *Incast stalls and the saturating-storm blackout* are specifically a
  property of lossless RoCE's PFC. Transports that abandon PFC
  (IRN-style selective-repeat lossy RDMA [SIGCOMM'18], Ultra Ethernet
  Transport) remove this stall class outright.

Framing: JigSaw layers above the fabric transport and requires only
reliable, per-connection-ordered delivery — these tails are the
fabric's, shared by every RDMA tenant, and they shrink on the fabric's
own transport roadmap with no changes to JigSaw. Design note to state
proactively: transports that deliver out of order within a connection
(UET default modes, AWS SRD) would need explicit completion fences
where JigSaw currently relies on same-QP ordering (payload before
trigger); message-level completions provide exactly that hook.

## Per-app E2E sweep (`run_apps.sh`, prefix `e2e_`, figure `fig_congestion`)

**What it is.** The 20 Vortex app traces replayed with their compute
cycles modeled: `JIGSAW_COMPUTE_NS_PER_CYCLE = 4/6 ns`, i.e. cycles ×
4 ns at the 250 MHz FPGA scaled by 6 to the Vortex-ASIC clock — the
same cs6 convention and disclosure as the testbed cycles-scale sweep
("compute scaled to the Vortex-ASIC clock, cycles/6, arXiv:2512.00053").
With compute in the replay, an application's total time is END-TO-END,
so per-app slowdowns vs. `e2e_load0` are honest app-level congestion
numbers — this is the experiment that satisfies the
apps-must-include-compute rule.

**What stays modeled at zero, and the resulting bias.** Non-compute
endpoint costs (controller processing, DMA engine, per-op setup) remain
0 — we cannot measure endpoint behavior into a network simulator
honestly. Consequence: the simulated communication *share* is slightly
smaller than the real system's, so e2e slowdowns are mildly
UNDERSTATED; the error is bounded by the (small) communication share
and must be disclosed in one sentence.

**Validation.** Idle per-app totals match testbed-derived predictions
within a few percent (spmv 38.5 ms, transpose 43.0 ms, guassian
50.7 ms, suite ~202 ms/run at the ASIC clock) — compute dominates, so
the trace-exact cycles anchor the absolutes.

**Scenarios.** Same topology/placement/loads/seeds; `JIGSAW_RUNS 2`,
background `-t 0.9` (battery ~0.2 s/run must complete inside
steady-state congestion; verify with
`analyze.py --prefix e2e_ --bg-end 2.9`). No incast arm — the
incast/PFC story lives in fig_dct.

**Figure (`plot_experiments.py` → `fig_congestion`).** Single panel in
the paper's E2E bar style (jigsaw-overall/plot_benchmarks.py): one
group per app + trailing geomean group, one bar per load, log y, seed
min-max whiskers, y = E2E slowdown; ratio annotations on the geomean
group and the single worst bar. Expected reading: compute-heavy apps
≈ 1.0×, comm-heavy apps visibly above — congestion barely moves
compute-bound apps end-to-end, and fig_dct explains where the pain
actually lives.

**Results.** [PENDING — loaded-sweep campaign interrupted Jul 23
(load0, load30 ×3, load50_s1 done; resumable — run_apps.sh skips
existing outputs); per user decision the paper's congestion figure is
fig_dct only, so the loaded sweep is supplementary/validation. Restart
when convenient and write the numbers here.]

## A.2: topology delta + RTT curve (`run_a2.sh`, MEASURED Jul 23)

Idle-fabric app batteries, compute at the ASIC clock (identical
convention to the e2e_ sweep), sim-vs-sim ratios only. Zero endpoint
costs understate the communication share, so these OVERSTATE the RTT
penalty — conservative upper bounds.

**Topology delta** (1-switch `topo_2n1s` → k=4 fat-tree cross-pod,
1 µs/link; figure: `plot_a2.py` → `fig_a2_topology`, house-style
absolute-time bars with ratio annotations): **geomean 1.042×** — moving the device from next-door to
across a 3-tier datacenter costs ~4 % end-to-end. Compute-heavy apps
are untouched (transpose 1.002×, spmv 1.003×, kmeans 1.005×); the
worst case is the MMIO-heaviest app, bfs, at 1.219×. The per-op costs
behind this are the fig_dct idle baselines (mmio 24.4 µs, 1 MiB H2D
111.6 µs cross-pod).

**RTT curve** (fat-tree, per-link propagation delay swept; ratios vs.
the 0.5 µs/link point):

| per-link delay | geomean e2e | worst app |
|---|---|---|
| 0.5 µs | 1.000× | 1.000× |
| 1 µs | 1.031× | 1.156× |
| 2.5 µs | 1.119× | 1.620× |
| 5 µs | 1.262× | 2.331× |

Monotone, graceful degradation across the realistic datacenter RTT
range; even at the generous 5 µs/link end (well beyond typical 3-tier
fabrics) the geomean penalty is ~26 %. Together with fig_dct (the
congestion axis), this answers review A.2's "would the results hold
cross-rack": path length costs ~4 % (bounded), congestion costs are
tail-bounded, and both are quantified rather than asserted.

Robustness sentence (optional, no figure): rerun one load point with
`CC_MODE 3` (HPCC) / `CC_MODE 7` (TIMELY) in the scenario config —
expect HPCC-class CC to shrink the small-op queueing tails and leave
the incast story unchanged.

## Methodology (paper text source)

**Simulator.** We use the DCQCN authors' packet-level ns-3 simulator as
released with HPCC [SIGCOMM'19], which implements RoCEv2 RC transport with
go-back-N, DCQCN (the reference implementation), PFC (802.1Qbb) with a
Broadcom-style shared-buffer switch model, and ECN. The simulator is
unmodified except for an auditable extension: a receiver-side delivery
notification and *persistent* queue pairs that applications append bytes
to, so a long-lived RC connection can be modeled (stock QPs are one-shot
flows). Configuration follows the HPCC defaults: 100 Gbps links, 1 µs
propagation, 1000 B packets, DCQCN with the per-linkspeed ECN thresholds
(KMIN 400 KB / KMAX 1600 KB / PMAX 0.2 at 100 G), dynamic PFC thresholds,
32 MB shared buffer.

**JigSaw traffic model.** We replay JigSaw's device interactions with
their real dependencies. The single RC QP of the real system provides one
ordered channel per direction; we model it as two persistent byte streams.
Per trace event the host appends [H2D payload][MMIO setup writes +
trigger][status polls...] to the host→device stream — so a trigger can
never overtake its payload, a poll can never observe the previous event's
status, polls queue behind in-flight payloads, and congestion-control
state persists across events exactly as on a real connection. D2H payloads
travel on the device→host stream; poll responses are 64 B messages whose
done/pending value is signaled out-of-band (simulated packets carry no
payload data), with the host joining on the D2H stream frontier before
acting on "done" — preserving the placement-ordering semantics of real RC.
Status polling is strictly serialized, like the guest's blocking MMIO
reads. Endpoint-local costs are attributes on the replay apps: in the
DCT benchmark and the zero-compute replay ALL of them (staging copies,
device DMA, compute) are 0, which models the **hardware JigSaw** (the
controllers add no endpoint latency) and isolates what the *network*
does to JigSaw's traffic pattern; in the per-app E2E sweep only
compute is nonzero (`ComputeNsPerCycle`, the disclosed ASIC clock —
see its section above).

**Scope: hardware JigSaw only.** The software-forwarder baseline is
evaluated exclusively on the real testbed (its costs are CPU- and
memcpy-bound endpoint effects that a packet-level network simulation
would have to assume rather than measure); simulating it here would add
modeled constants without adding evidence. The congestion study asks a
network question, and both systems present the same traffic shape to
the fabric — small control messages and bulk payloads on one RC
connection — so the hardware-JigSaw replay covers it.

Zero compute (DCT benchmark) is a deliberate design choice, for two
reasons. First, it makes every operation pure communication, so per-op
slowdowns measure exactly what congestion does to JigSaw's wire
pattern — undiluted by compute time. Second, back-to-back operations
give the maximum network duty cycle, so DCT results **upper-bound**
JigSaw's congestion exposure for *any* accelerator speed: real compute
gaps only thin the sustained load. The DCT benchmark therefore carries
no accelerator-clock assumption at all; the per-app E2E sweep is the
one place a clock enters the simulation, and it uses the same
disclosed Vortex-ASIC convention as the testbed cycles-scale sweep.

**Workload.** App sweeps: all 20 Vortex OpenCL applications from the
end-to-end evaluation (bfs … vecadd; 384 trace events; transfer sizes
clamped and 64 B-rounded identically to the testbed harness), converted
from the testbed's `traces.hpp`. Applications replay sequentially,
events back-to-back within an application; the set is replayed 3× per
scenario in the zero-compute sweep and 2× in the e2e_ sweep to sample
different congestion phases. DCT benchmark: the synthetic class trace
(`gen_dct_trace.py`, round-robin interleaved).

**Topology and placement.** k=4 fat-tree: 16 hosts, 20 switches, 1:1
oversubscription. The JigSaw host (node 0) and device (node 15) sit in
different pods, so every JigSaw byte crosses the full three tiers
(edge–agg–core–agg–edge) — a cross-rack, cross-pod path.

**Background traffic.** WebSearch flow-size CDF with per-host Poisson
arrivals at 30/50/70/90 % of link capacity, all-to-all among the 14
non-JigSaw hosts; the JigSaw nodes carry only JigSaw traffic, so
degradation comes from shared fabric queues, not endpoint NIC contention.
Background hosts are *not* synchronized: each host's first arrival is an
independent exponential draw after t = 2.0 s and its process is Poisson
(memoryless) thereafter, so arrival phases are randomized per host and
the aggregate reaches steady state within a few inter-arrival times.
Backgrounds are generated with fixed seeds (3 seeds per load level;
same-seed flow files are byte-identical) and start 10 ms before the
replay — several times the largest flow's drain time (~2.4 ms at 100 G)
— so the replay observes steady-state congestion only. The incast
scenarios are deterministic and deliberately synchronized — all 12
senders fire at the same instant (that synchronization is what defines
incast and overflows the buffer): 12 senders burst 4 MiB each into the
host sharing the device's ToR; the 48 MiB aggregate exceeds the 32 MB
shared buffer, engaging PFC pause propagation (a smaller 8×1 MiB incast
stays below the dynamic thresholds and is absorbed by ECN/DCQCN alone).
Two burst periods: **12 ms** (`dct_incast`, the reported periodic
incast: ~4 ms drain + ~8 ms gap) and **4 ms** (`dct_incastsat`, the
saturating storm: demand ≈ line rate, no gaps — reported as a blackout
bound only; see the DCT results).

**Metric.** Per-event slowdown: each replayed event's duration divided by
the same event's duration in the uncongested baseline (joined by
application, run, and event index). We report pooled median/p95/p99 per
scenario family, across-seed ranges, and PFC pause counts from the switch
logs as evidence the lossless machinery engaged.

## Topology: k=4 fat-tree (`gen_fattree.py`)

16 hosts (nodes 0–15), 20 switches (16–35), all links 100 Gbps / 1 µs,
1:1 oversubscription.

*Why k=4 (paper text).* No reviewer asked for a fat-tree per se:
review A asked for "at least two tiers, possibly three" and review C
for congestion from competing traffic. The k=4 fat-tree is the
smallest standard 3-tier Clos that satisfies both at once: cross-pod
placement forces every operation across all three tiers (5 hops, no
shortcut), 14 non-JigSaw hosts provide genuine competing traffic over
shared edge/agg/core links and shared switch buffers (with a ToR
neighbor for the incast), and it follows the topology conventions of
the DCQCN/HPCC simulator lineage, so the setup is instantly
recognizable. Scaling up (k=8, 128 hosts) would lengthen neither the
measured path (still 5 hops) nor add any congestion mechanism —
queueing, DCQCN, and PFC propagation all already engage — while
multiplying background-simulation cost ~8×.

```
        core:         32      33          34      35
                       `--------`----+----'--------'
                                     |
          every EVEN agg (24,26,28,30) -> cores {32,33}
          every ODD  agg (25,27,29,31) -> cores {34,35}
                                     |
        agg:      24  25    26  27   |  28  29    30  31
                  |\ /|     |\ /|    |  |\ /|     |\ /|
                  | X |     | X |    |  | X |     | X |     (edge-agg:
        edge:     16  17    18  19   |  20  21    22  23     full mesh
                  /\  /\    /\  /\   |  /\  /\    /\  /\     per pod)
        hosts:   0 1  2 3  4 5  6 7  | 8 9 10 11 12 13 14 15
                 ---pod0--- ---pod1--|---pod2---- ---pod3---
                 ^                                     ^  ^
                 JigSaw host (0)          incast tgt (14) JigSaw device (15)
                                          [both on edge 23]
```

JigSaw placement: **host = node 0 (pod 0), device = node 15 (pod 3)** — the
JigSaw path crosses edge → agg → core → agg → edge, i.e., a full 3-tier
cross-pod (cross-rack) path. Node 14 shares the device's ToR (edge 23).

```
JigSaw path (5 hops):
  host 0 -- edge16 -- agg24/25 -- core -- agg30/31 -- edge23 -- device 15
```

## Scenario 1: background load sweep (`load30/50/70/90`)

WebSearch flow-size CDF, Poisson arrivals at X% of link capacity, all-to-all
among hosts 1–14 (flows touching the JigSaw nodes 0 and 15 are filtered
out, so the JigSaw NICs are never directly contended — the degradation
comes from shared fabric queues on the edge/agg/core hops).

```
   background:  hosts 1..14  <-- all-to-all Poisson, WebSearch CDF -->
   measured:    host 0  ==== JigSaw replay traffic ====>  device 15
                        (shares edge/agg/core links and switch buffers
                         with the background flows; DCQCN + PFC active)
```

- Background starts at t=2.0 s; JigSaw starts at t=2.01 s (10 ms warm-up).
- Battery repetitions: `JIGSAW_RUNS 3` (DCT + zero-compute replay),
  `JIGSAW_RUNS 2` (e2e_ sweep, whose battery is ~0.2 s/run).
- Background duration per sweep: `-t 0.2` (zero-compute replay),
  `-t 0.5` (DCT), `-t 0.9` (e2e_) — each sized so the whole battery
  completes inside steady-state congestion (guard-verified).
- `*load0` = same topology and placement, empty flow file (one baseline
  per sweep prefix).

## Scenario 2: incast into the device's ToR (`dct_incast` / `dct_incastsat`)

The classic PFC-pressure pattern: 12 synchronized senders each burst
4 MiB to node 14. The 48 MiB aggregate burst exceeds the 32 MB shared
switch buffer, so this genuinely engages PFC pause propagation upstream
— squeezing the JigSaw device's traffic on the same switch without any
background flow touching the JigSaw nodes. (Sizing matters: 8×1 MiB
stays under the dynamic thresholds and only exercises ECN/DCQCN —
still a valid congestion scenario, but not a PFC demonstration.)
Period matters even more: at a 12 ms period (`dct_incast`) bursts drain
(~4 ms) and leave gaps — the classic periodic incast, reported with
percentiles; at a 4 ms period (`dct_incastsat`) aggregate demand ≈
line rate and the wire blacks out — reported as a blackout bound only,
because the measured battery mostly completes after the storm (the
steady-state guard catches this; the original app-trace `incast` run
used the 4 ms period and its percentiles are superseded for the same
reason).

```
   senders 1..13 ====\
   (12 of them)       >====>  edge 23  --> host 14   (12:1 incast,
                     /           |                     48 MiB per burst)
   (pause frames    /            +--> device 15      (JigSaw, victim of
    propagate up   /                                   PFC backpressure)
    toward agg/core)
```

Knobs: `gen_incast.py -m <senders> -s <burst bytes> -p <period s>`.

## Outputs

Per scenario `mix/jigsaw/exp_<scenario>_*`:
- `events.txt` — per-event: app, run, event, kind, h2d, d2h, cycles,
  start/end/duration (ns), polls. The primary result.
- `pfc.txt` — PFC pause/resume events (time, node, port, type 1=pause);
  `analyze.py` reports pause counts as evidence congestion engaged the
  lossless machinery.
- `fct.txt`, `qlen.txt` — stock flow-completion and queue-length logs.

`analyze.py` prints: per-scenario median/p95/p99 event slowdown vs. the
prefix's `load0`, PFC pause counts, and per-app median slowdowns
(`--prefix e2e_` for the with-compute sweep, `--bg-end` for the
steady-state guard); `analyze_dct.py` covers the `dct_*` scenarios.
Both paper figures need numpy+matplotlib, e.g.
`nix-shell -p "python3.withPackages (p: [p.numpy p.matplotlib])"`.

## Results and conclusions (zero-compute app replay — SUPPORTING evidence)

Numbers from the seeded 3-seed sweep (`analyze.py` output); all endpoint
costs 0 = hardware JigSaw wire behavior. For the paper these back the
correctness claim and cross-check the DCT curves; per-app slowdown
numbers are NOT paper results (see the scope note at the top — with
compute they are the e2e_ sweep's job, and without compute they must
not be shown as app results).

### Background load sweep (analyze.py percentile table)

**Observation.** The median event slowdown is nearly flat: 1.007 / 1.016 /
1.026 / 1.030 at 30/50/70/90 % background load — the *typical* device
interaction is essentially unaffected even on a heavily loaded fabric.
Congestion manifests almost exclusively in the tail: p95 grows from 2.2×
to 4.1× and p99 from 4.4× to 11.7× across the sweep. Across-seed ranges
are tight (medians within ±0.002; p99 ranges narrow relative to the
effect size), so these are stable properties of the load level, not
artifacts of a particular background draw. PFC stays essentially inactive
under realistic load: zero pause frames up to 70 % and only 65 at 90 %
(four orders of magnitude fewer than under incast) — DCQCN's ECN-based
control keeps queues below the lossless thresholds almost always.

**Explanation.** JigSaw's control messages are single packets and its
payloads are small relative to the background elephants (WebSearch puts
most bytes in multi-MB flows). DCQCN keeps average queues short, so most
events observe near-baseline RTTs; the tail consists of events that
happen to share a switch queue with an elephant in flight, paying tens of
microseconds to milliseconds of queueing on one or more of the five hops.
The per-app medians confirm this: applications dominated by many small
transfer events accumulate more exposures to tail RTTs (spmv 3.5×,
dotproduct 1.7×, transpose 1.7× at 70 %), while apps dominated by few
bulk transfers amortize them (guassian, blackscholes, bfs ≤ 1.03×).

**Per-application view (analyze.py table; INTERNAL — not a paper
figure).** Event-level pooled percentiles weight applications by their
event count — guassian alone contributes 68 % of the samples — so we
also computed each application's *total communication time* slowdown,
weighting every app equally: geomean 1.65× / 1.85× / 2.0× / 2.5× at
30/50/70/90 % load, ranging from ~1.1× (bulk-transfer apps) to 11×
(spmv, many small transfers). With endpoint costs at 0 these totals are
the communication component only, so they are NOT app results — the
per-app paper figure comes from the e2e_ sweep (compute included);
these numbers serve as its communication-side cross-check.

**Takeaway.** *On a congested three-tier RoCE fabric governed by DCQCN,
hardware JigSaw's median interaction latency is within 3 % of the
uncongested case even at 90 % background load, and the communication
component of a whole application inflates by 1.6–2.5× (geomean) as its
tail events absorb the queueing (p99 ≤ 12×) — the same tail inflation
any RDMA tenant on the fabric experiences — and never a correctness
issue: every event in every scenario completes, in order.*

### Per-event-class view (`analyze.py` table, paper text)

The per-app panel shows *that* applications differ; the class view shows
*why*. Splitting every replayed event by kind separates the two
congestion mechanisms:

| load | bulk H2D (med/p95/p99) | bulk D2H | bundle/MMIO |
|---|---|---|---|
| 30% | 1.08 / 4.3 / 9.4 | 1.07 / 3.0 / 7.4 | 1.01 / 1.4 / 3.1 |
| 50% | 1.17 / 7.9 / 14.6 | 1.12 / 4.4 / 10.3 | 1.01 / 2.1 / 3.7 |
| 70% | 1.32 / 9.3 / 19.1 | 1.20 / 4.5 / 10.6 | 1.02 / 2.4 / 4.7 |
| 90% | 1.38 / 12.2 / 26.8 | 1.34 / 6.5 / 10.3 | 1.02 / 2.8 / 5.3 |
| incast | 1.01 / 109 / 268 | 1.00 / 1.0 / 188 | 1.00 / 90 / 278 |

Bulk transfers are many-packet flows: under load their tails inflate
via shared-queue occupancy and DCQCN throttling (H2D p99 9.4x -> 26.8x
across the sweep; H2D exceeds D2H because the host->device direction
shares more path segments with the background pattern). Bundle events
are 64 B MMIO round trips: they suffer only per-packet queueing
latency, so their tail stays bounded (p99 3.1x -> 5.3x) and their
median is essentially 1.0 everywhere. Incast is the exception that
proves the mechanism: there, PFC pauses stall the wire itself, so all
three classes share the same catastrophic tail (~90% of events are
fine; the ~10% overlapping a pause see 100-280x).

This is also why the workload replays all 20 applications rather than
the event-richest one: an application's congestion exposure is set by
its event mix (guassian = almost all bundles -> bounded latency tail;
spmv/kmeans = bulk-dominated -> throttling tail), and a single app
would sample only one mechanism.

### Saturating incast (app-trace run) — SUPERSEDED

> **SUPERSEDED (Jul 23).** The DCT campaign's steady-state guard showed
> this scenario (4 ms period = continuous link-rate demand) blacks out
> the wire: 817/1152 events here finished AFTER the storm, so the
> percentiles below mix uncongested samples and the "~90 % unaffected"
> reading is a timing artifact, not storm gaps. Superseded by the DCT
> periodic-incast (real gaps) + saturating-storm blackout-bound
> analysis in the DCT results section above. Kept for the record.

**Observation.** Under a pathological 12:1 incast into the device's ToR
(48 MiB aggregate bursts every 4 ms, exceeding the 32 MB shared buffer),
the fabric generated ~238k PFC pause frames. The slowdown CDF shows ~90 %
of events unaffected (the gaps between bursts) and a heavy tail: p99 =
274×, worst single events ~460× — a 24 µs event stalled to ~10 ms while
the burst drains (~3.8 ms at 100 G) and pause frames propagate through
the shared ToR. The median is exactly 1.0. In contrast, a milder 8×1 MiB
incast produced *zero* pauses: everything below buffer-exceeding overload
is absorbed by ECN/DCQCN and shows up only as panel-(a)-style tail
inflation.

**Explanation.** PFC is a blunt, hop-by-hop mechanism: once the incast
overflows the dynamic thresholds, pause frames stop *all* traffic in the
priority class on the paused ports, including JigSaw's — classic
victim-flow / head-of-line blocking. The stall duration is bounded by the
burst drain time, after which RC ordering resumes delivery untouched; the
polling protocol observes a late completion, never a wrong one.

**Takeaway.** *PFC pause storms can stall individual JigSaw interactions
by 2–3 orders of magnitude, but (i) they require pathological
buffer-exceeding incast — realistic load levels never trigger PFC —
(ii) they stall every RC tenant of the fabric identically, and (iii) they
never violate JigSaw's ordering or completion semantics. The standard
production mitigations (traffic-class isolation, DCQCN tuning) apply
unchanged; JigSaw requires nothing bespoke.*

### Correctness under congestion

Across all scenarios (including the pause storm), all 1152 replayed
events complete with their dependencies intact — empirical support for
the semantic argument that RoCE's congestion mechanisms delay but never
reorder or drop JigSaw's traffic, so polling-based completion detection
remains equivalent to the uncongested case.

## RoCE mechanisms exercised (review C.3)

- **DCQCN** — `CC_MODE 1`, the reference implementation (this simulator is
  the DCQCN authors'): ECN marking (KMIN/KMAX/PMAX per link speed), CNPs,
  rate decrease/recovery on the JigSaw streams like any other QP.
- **PFC (802.1Qbb)** — qbb-net-device + Broadcom shared-buffer switch
  model, dynamic thresholds; pauses logged and counted.
- **RC transport with go-back-N** — as deployed RoCEv2 NICs of the DCQCN
  generation (selective repeat is newer; noted as a caveat in the paper).
