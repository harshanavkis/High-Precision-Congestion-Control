# JigSaw congestion experiments

Fat-tree load sweep + incast (PFC pressure) for the JigSaw replay traffic.
All endpoint-local costs are 0, so every measured slowdown is **network-
induced** — the question the review actually asks. The uncongested fat-tree
run (`load0`) is the baseline all scenarios are normalized against.

```
nix-shell --run "experiments/run_experiments.sh 30 50 70 90"   # run all (SEEDS="1 2 3" default)
python3 experiments/analyze.py                                  # tables
python3 experiments/plot_experiments.py                         # figure
```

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
reads. All endpoint-local costs (staging copies, device DMA, compute) are
set to 0, which models the **hardware JigSaw** (the controllers add no
endpoint latency): measured slowdowns isolate what the *network* does to
JigSaw's traffic pattern. The software forwarder is evaluated on the real
testbed, not in simulation; the endpoint-cost knobs exist but are unused
here.

**Workload.** The 20 Vortex OpenCL applications from the end-to-end
evaluation (384 trace events; transfer sizes clamped and 64 B-rounded
identically to the testbed harness), replayed 3× per scenario to sample
different congestion phases. Events execute back-to-back per application.

**Topology and placement.** k=4 fat-tree: 16 hosts, 20 switches, 1:1
oversubscription. The JigSaw host (node 0) and device (node 15) sit in
different pods, so every JigSaw byte crosses the full three tiers
(edge–agg–core–agg–edge) — a cross-rack, cross-pod path.

**Background traffic.** WebSearch flow-size CDF with per-host Poisson
arrivals at 30/50/70/90 % of link capacity, all-to-all among the 14
non-JigSaw hosts; the JigSaw nodes carry only JigSaw traffic, so
degradation comes from shared fabric queues, not endpoint NIC contention.
Backgrounds are generated with fixed seeds (3 seeds per load level;
same-seed flow files are byte-identical) and start 10 ms before the
replay for warm-up. The incast scenario is deterministic: 12 senders
burst 4 MiB each every 4 ms into the host sharing the device's ToR;
the 48 MiB aggregate burst exceeds the 32 MB shared buffer, engaging PFC
pause propagation (a smaller 8×1 MiB incast stays below the dynamic
thresholds and is absorbed by ECN/DCQCN alone).

**Metric.** Per-event slowdown: each replayed event's duration divided by
the same event's duration in the uncongested baseline (joined by
application, run, and event index). We report pooled median/p95/p99 per
scenario family, across-seed ranges, and PFC pause counts from the switch
logs as evidence the lossless machinery engaged.

## Topology: k=4 fat-tree (`gen_fattree.py`)

16 hosts (nodes 0–15), 20 switches (16–35), all links 100 Gbps / 1 µs,
1:1 oversubscription.

```
                 core:      32    33    34    35
                            /\     \     \     \    (each agg pair connects
                           /  \     \     \     \    to 2 cores: a0->32,33
        agg:     24  25   26  27    28  29     30  31       a1->34,35)
                 |\ /|    |\ /|     |\ /|      |\ /|
                 | X |    | X |     | X |      | X |
        edge:    16  17   18  19    20  21     22  23
                 /\  /\   /\  /\    /\  /\     /\  /\
      hosts:    0 1  2 3  4 5 6 7  8 9 10 11 12 13 14 15
                ----pod0-- ---pod1--- ---pod2--- ---pod3---
                ^JigSaw                              ^^
                 host (node 0)            incast     JigSaw
                                          target     device
                                          (node 14)  (node 15)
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
- `JIGSAW_RUNS 3`: the full Vortex trace (20 apps / 384 events) replayed
  3× to sample different congestion phases.
- `load0` = same topology and placement, empty flow file.

## Scenario 2: incast into the device's ToR (`incast`)

The classic PFC-pressure pattern: 12 synchronized senders each burst 4 MiB
to node 14 every 4 ms. The 48 MiB aggregate burst exceeds the 32 MB shared
switch buffer, so this genuinely engages PFC pause propagation upstream —
squeezing the JigSaw device's traffic on the same switch without any
background flow touching the JigSaw nodes. (Sizing matters: 8×1 MiB stays
under the dynamic thresholds and only exercises ECN/DCQCN — still a valid
congestion scenario, but not a PFC demonstration.)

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

`analyze.py` prints: per-scenario median/p95/p99 event slowdown vs.
`load0`, total replay time, PFC pause counts, and per-app median slowdowns.

## Paper figure

`plot_experiments.py` (style follows jigsaw-overall/plot_benchmarks.py;
needs numpy+matplotlib, e.g. `nix-shell -p "python3.withPackages (p: [p.numpy p.matplotlib])"`):

```
python3 experiments/plot_experiments.py   # -> experiments/fig_congestion.{png,pdf}
```

Two panels:
- **(a)** median/p95/p99 event slowdown vs. background load (x = 30..90 %).
  Cross-pod placement makes this simultaneously the multi-tier/cross-rack
  answer to review A.2.
- **(b)** incast: slowdown distribution (or time series around bursts)
  under PFC pause pressure.

Robustness sentence (optional, no figure): rerun one load point with
`CC_MODE 3` (HPCC) / `CC_MODE 7` (TIMELY) in the scenario config.

## RoCE mechanisms exercised (review C.3)

- **DCQCN** — `CC_MODE 1`, the reference implementation (this simulator is
  the DCQCN authors'): ECN marking (KMIN/KMAX/PMAX per link speed), CNPs,
  rate decrease/recovery on the JigSaw streams like any other QP.
- **PFC (802.1Qbb)** — qbb-net-device + Broadcom shared-buffer switch
  model, dynamic thresholds; pauses logged and counted.
- **RC transport with go-back-N** — as deployed RoCEv2 NICs of the DCQCN
  generation (selective repeat is newer; noted as a caveat in the paper).
