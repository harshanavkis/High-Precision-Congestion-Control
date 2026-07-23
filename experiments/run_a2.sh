#!/usr/bin/env bash
# A.2 (multi-tier / RTT) — simulation-based answer, idle-fabric runs.
#
# Replaces the testbed RTT-injection sweep (a hw delay knob would need
# controller RTL changes; sw-path-only injection measures the wrong
# system). Two parts, both with the app battery and compute at the
# Vortex-ASIC clock (cycles x 4ns/6 — SAME convention as run_apps.sh,
# so the topology delta divides two like-for-like batteries and
# isolates only the path):
#
#   1. Topology delta: a2_1sw = 1-switch topology (topo_2n1s, the
#      calibration layout: host 0 - switch - device 1) vs. the k=4
#      fat-tree baseline exp_e2e_load0 (from run_apps.sh) — the e2e
#      cost of moving the device from next-door to 3 tiers away.
#   2. RTT curve: fat-tree, idle, per-link propagation delay swept
#      0.5/2.5/5 us (the 1 us point IS exp_e2e_load0) — e2e vs. RTT.
#
# All runs are idle (flow_none): minutes each. Honesty note for the
# paper: endpoint costs are 0 in sim, so the communication share is
# understated and the RTT penalty is OVERSTATED — conservative upper
# bounds. Do NOT compare these absolutes against testbed measurements
# (added RTT offsets missing endpoint costs; only sim-vs-sim ratios
# are meaningful).
#
# Run inside nix-shell AFTER run_apps.sh has finished (waf lock):
#   nix-shell --run "experiments/run_a2.sh"
# Analyze: python3 experiments/analyze_a2.py
set -e
cd "$(dirname "$0")/.."
SIM=simulation
MIX=$SIM/mix/jigsaw
COMPUTE_NS_PER_CYCLE="0.666667"

python2 experiments/gen_fattree.py > $MIX/topo_fat_k4.txt
for D in 500 2500 5000; do
	sed "s|1000ns|${D}ns|" $MIX/topo_fat_k4.txt > $MIX/topo_fat_k4_d${D}.txt
done

write_config () { # $1 = scenario, $2 = topology file, $3 = host, $4 = device
	sed -e "s|TOPOLOGY_FILE .*|TOPOLOGY_FILE $2|" \
	    -e "s|FLOW_FILE .*|FLOW_FILE mix/jigsaw/flow_none.txt|" \
	    -e "s|TRACE_OUTPUT_FILE .*|TRACE_OUTPUT_FILE mix/jigsaw/exp_$1_mix.tr|" \
	    -e "s|FCT_OUTPUT_FILE .*|FCT_OUTPUT_FILE mix/jigsaw/exp_$1_fct.txt|" \
	    -e "s|PFC_OUTPUT_FILE .*|PFC_OUTPUT_FILE mix/jigsaw/exp_$1_pfc.txt|" \
	    -e "s|QLEN_MON_FILE .*|QLEN_MON_FILE mix/jigsaw/exp_$1_qlen.txt|" \
	    -e "s|JIGSAW_TRACE_FILE .*|JIGSAW_TRACE_FILE mix/jigsaw/trace_vortex.txt|" \
	    -e "s|JIGSAW_OUTPUT_FILE .*|JIGSAW_OUTPUT_FILE mix/jigsaw/exp_$1_events.txt|" \
	    -e "s|JIGSAW_HOST_NODE .*|JIGSAW_HOST_NODE $3|" \
	    -e "s|JIGSAW_DEVICE_NODE .*|JIGSAW_DEVICE_NODE $4|" \
	    -e "s|JIGSAW_RUNS .*|JIGSAW_RUNS 2|" \
	    -e "s|JIGSAW_START_S .*|JIGSAW_START_S 2.01|" \
	    -e "s|JIGSAW_COMPUTE_NS_PER_CYCLE .*|JIGSAW_COMPUTE_NS_PER_CYCLE $COMPUTE_NS_PER_CYCLE|" \
	    -e "s|SIMULATOR_STOP_TIME .*|SIMULATOR_STOP_TIME 4.50|" \
	    $MIX/config_calib.txt > $MIX/config_exp_$1.txt
}

# All scenarios run IN PARALLEL by invoking the built ns-3 binary
# directly (validated byte-identical to a ./waf --run of the same
# config; waf's lock would serialize concurrent invocations). If
# sources changed, run `python2 ./waf` once first to rebuild.
run_one () { # $1 = scenario name (backgrounded by the caller)
	echo "=== scenario $1: started ==="
	(cd $SIM && LD_LIBRARY_PATH=build ./build/scratch/jigsaw \
		"mix/jigsaw/config_exp_$1.txt" \
		> "mix/jigsaw/log_$1.txt" 2>&1)
	echo "=== scenario $1: done ($(tail -2 $MIX/log_$1.txt | head -1)) ==="
}

# 1-switch: calibration layout (host 0 - switch 2 - device 1)
write_config a2_1sw mix/jigsaw/topo_2n1s.txt 0 1
run_one a2_1sw &

# RTT curve on the fat-tree (host 0, device 15, cross-pod)
for D in 500 2500 5000; do
	write_config a2_rtt${D} mix/jigsaw/topo_fat_k4_d${D}.txt 0 15
	run_one a2_rtt${D} &
done
wait

echo "=== done; analyze with: python3 experiments/analyze_a2.py ==="
