# JigSaw congestion simulation — running log

This repo is a clone of the DCQCN authors' ns-3 simulator as released with
HPCC (alibaba-edu/High-Precision-Congestion-Control), extended to replay
JigSaw's dependent device-interaction traffic (MMIO writes, payload
transfers, blocking status polls) under PFC/DCQCN congestion. Motivation:
our FPGA RoCE stack lacks correct PFC support, so congestion behavior is
evaluated here instead; see `NS3_SIM_PLAN.md` in the parent directory for
the full methodology.

Everything JigSaw-specific is an auditable diff on top of the unmodified
upstream history (`git log --author` or diff against upstream master).

## Modeling the RC QP (design rationale)

The real JigSaw connection is **one long-lived RC QP**. RC ordering is per
direction — the host's send queue orders all host→device messages among
themselves, the device's orders device→host — so semantically the QP is two
independent ordered channels. The simulation mirrors this with **two
persistent byte-stream QPs** (a small extension to the stock simulator,
where a QP is otherwise a one-shot fixed-size flow):

- **host→device stream:** per event, `[h2d payload][setup+trigger][poll]
  [poll]…` appended back-to-back with no artificial waits. This is exactly
  the real send-queue order: the trigger can never overtake the payload, a
  poll can never overtake the trigger or the status-clear write, a poll
  queues behind an in-flight payload, and — critically — polls, ctrl and
  payloads share the stream's **DCQCN/CC state**, which persists across
  events like a real connection (a rate-limited payload burst slows the
  polls that follow it).
- **device→host stream:** D2H payloads, same properties.
- **Poll responses** are the one thing that cannot ride the streams: the
  response *value* (done vs. pending) must be visible to the application,
  but simulated packets carry no data. Each response is a separate 64 B
  one-shot QP whose dport encodes done/pending. Semantics are preserved by
  an explicit host-side join: "done" is never acted upon before the D2H
  stream frontier covers the event's payload (the real system gets this
  from same-QP placement ordering). Residual approximation: response
  packets don't queue behind in-flight D2H payload bytes (64 B vs.
  megabytes, identical across compared configurations).
- Streams rotate per (run, trace-app) so the uint32 packet sequence space
  is never exhausted; both endpoints rotate at the same script position.

Earlier iterations modeled every message as its own one-shot QP and
recovered ordering by waiting for the predecessor's ACK. That cost one
artificial RTT per dependency and — worse — reset congestion-control state
per message, losing the payload→poll rate coupling that motivates the
dependent-replay methodology in the first place. The persistent-stream
model removes both problems (measured on the smoke trace: bundle events
19 µs → 10.9 µs with all local costs 0).

## Status log (newest first)

### 5 — Persistent-stream RC QP model
- Sim core: `RdmaQueuePair::m_posted` (append-based sending),
  `RdmaHw::CreatePersistentQp` / `PostBytes` (wakes the NIC via
  `TriggerTransmit`, preserving CC pacing — deliberately not `NewQp`,
  which resets `m_nextAvail`).
- Replay apps rewritten around the two streams (see "Modeling the RC QP").
  Device parses the h2d stream against the shared deterministic script;
  polling being strictly serialized makes the framing unambiguous.
- Validated: smoke (6 events), full Vortex (20 apps / 384 events, sim time
  9.3 ms → 7.7 ms vs. the ACK-wait model), 3-run stream-rotation test.

### 4 — Trace input, calibration topology, first end-to-end run
- `traces/convert_traces.py` converts the Vortex trace set (`traces.hpp`
  from `jigsaw_host_controller/sw_no_vm`) into the simulator's input format
  (`traces` subcommand; 20 apps / 384 events → committed as
  `simulation/mix/jigsaw/trace_vortex.txt`) and generates synthetic bulk
  sweeps for calibration (`sweep` subcommand). Sizes are clamped/64B-rounded
  exactly like the testbed harness (`clamp_dma`).
- Calibration setup: `mix/jigsaw/topo_2n1s.txt` (2 servers, 1 switch, 100G,
  1 µs links), `mix/jigsaw/config_calib.txt` (DCQCN, no background flows),
  `mix/jigsaw/trace_smoke.txt` (6 mixed events).
- First end-to-end run works:
  ```
  nix-shell
  cd simulation
  python2 ./waf --run 'scratch/jigsaw mix/jigsaw/config_calib.txt'
  cat mix/jigsaw/calib_events.txt
  ```
  Sanity (all local costs 0, pure network): 4 KiB H2D ≈ 12.5 µs
  (≈3 dependency RTTs at maxRtt 4.16 µs), 1 MiB H2D ≈ 99 µs (≈84 µs
  line-rate serialization + RTTs), 1 MiB D2H ≈ 95 µs with 22 polls
  overlapping the payload — matches the intended model.

### 3 — Replay applications + jigsaw main
- `src/applications/model/jigsaw-replay.{h,cc}`: `JigsawHostApp` /
  `JigsawDeviceApp` replay trace events with real dependencies (setup
  writes + trigger as one in-order flow; strictly serialized 64 B status
  polls; D2H payload pushed before any done response). All endpoint-local
  costs are attributes **defaulting to 0** (host/dev staging copies, DMA
  per-byte/fixed, compute per cycle, MMIO processing, poll gap).
- Same-QP ordering of the real system is reproduced by posting dependent
  flows only after the predecessor's ACK (payload → trigger → first poll;
  D2H payload → done response): one conservative extra RTT per dependency,
  identical across compared configurations.
- `scratch/jigsaw.cc` = stock `third.cc` + `JIGSAW_*` config keys + app
  installation; topology/CC/PFC/background-traffic machinery untouched.

### 2 — Receiver-side delivery hook
- `RdmaHw` gains an optional callback (sip, sport, dport, pg, in-order
  bytes delivered), fired when the delivery frontier advances; plumbed
  through `RdmaDriver`. The stock simulator only reports completion at the
  sender, which is insufficient for request-response traffic.

### 1 — Pinned build environment
- `shell.nix` pins gcc 5.5 + python 2.7 from nixpkgs 19.03 (the simulator
  is ns-3.17-based; upstream README requires gcc ≤ 5).
- Vanilla build verified:
  ```
  nix-shell
  cd simulation
  python2 ./waf configure
  python2 ./waf build -j16
  ```
  builds `build/scratch/third` (the stock flow-driven main) successfully.

## Roadmap

1. **[done] Build environment** — pinned toolchain, vanilla build verified.
2. **[done] Receiver-side delivery hook in RdmaHw.**
3. **[done] JigSaw replay application pair** — all local costs default 0.
4. **[done] Trace input + calibration topology + smoke run.**
5. **[done] Experiment harness** (`experiments/`) — see below. Decision: no
   testbed cost parameters needed; with all local costs 0 the simulation
   isolates *network-induced* degradation (the question C.3 actually asks),
   and the uncongested fat-tree run is the baseline every scenario is
   normalized against. The `JIGSAW_*` knobs remain available if endpoint
   costs are ever wanted.
6. **Run the sweep + plot** — one figure, two panels: (a) median/p95/p99
   event slowdown vs. background load (WebSearch CDF, 30–90 %, DCQCN+PFC,
   cross-pod 3-tier placement — doubles as the multi-tier answer to
   review A.2); (b) incast into the device's ToR (PFC pause pressure).
   Optional text numbers: rerun one load point with CC_MODE 3/7 (HPCC/
   TIMELY) for a robustness sentence.

## Experiments (`experiments/`)

- `gen_fattree.py` — k=4 fat-tree (16 hosts, 20 switches, 100G, 1:1);
  JigSaw host = node 0 (pod 0), device = node 15 (pod 3): full 3-tier
  cross-pod path.
- `run_experiments.sh` — generates topology, WebSearch background flow
  files at the requested loads (flows touching the JigSaw nodes are
  filtered out, so degradation comes from the fabric, not endpoint NIC
  contention), the incast pattern (8×1 MiB every 1 ms into host 14, which
  shares the device's ToR), the per-scenario configs, and runs everything:
  `nix-shell --run "experiments/run_experiments.sh 30 50 70 90"`.
- `gen_incast.py` — the incast flow generator.
- `analyze.py` — joins each scenario's per-event durations against the
  uncongested baseline by (app, run, event); reports median/p95/p99
  slowdown per scenario, per-app medians, and PFC pause counts from the
  pfc logs (evidence the lossless machinery actually engaged):
  `python3 experiments/analyze.py`.

Addressing the reviewer's named RoCE mechanisms: DCQCN is this simulator's
reference implementation (CC_MODE 1), PFC is 802.1Qbb in qbb-net-device
with the Broadcom shared-buffer switch model, ECN uses the per-linkspeed
KMIN/KMAX/PMAX profiles, transport is RC with go-back-N — the deployed
RoCEv2 stack. The persistent-QP change sits above all of it; JigSaw's
streams are ordinary QPs that get marked, rate-limited and paused.
