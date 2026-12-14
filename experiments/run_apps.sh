#!/usr/bin/env bash
# JigSaw per-application E2E congestion sweep — WITH compute.
#
# Replays the 20 Vortex app traces with their compute cycles modeled at
# the Vortex-ASIC clock (cycles x 4ns / 6 = 1.5 GHz; the cs6 convention
# of the testbed cycles-scale sweep — disclose in the paper), so per-app
# slowdowns vs. the uncongested run are END-TO-END application numbers,
# diluted by compute exactly as a real deployment would be. Complements
# the DCT benchmark (per-operation view, run_dct.sh); scenario prefix
# e2e_. No incast arm — the incast/PFC story lives in the DCT figure.
#
# Run inside nix-shell:
#   nix-shell --run "experiments/run_apps.sh [loads...]"
#
# Outputs: mix/jigsaw/exp_e2e_<scenario>_events.txt.
# Analyze: python3 experiments/analyze.py --prefix e2e_
set -e
cd "$(dirname "$0")/.."
SIM=simulation
MIX=$SIM/mix/jigsaw
LOADS="${@:-30 50 70 90}"
# "idle": only the idle fat-tree run (e2e_load0), the reference of the topology figure
[ "$LOADS" = idle ] && LOADS=""
SEEDS="${SEEDS:-1 2 3}"
BG_HOSTS="1,2,3,4,5,6,7,8,9,10,11,12,13,14"
# 4 ns/cycle (250 MHz FPGA) / 6 = Vortex-ASIC clock (arXiv:2512.00053)
COMPUTE_NS_PER_CYCLE="0.666667"

python2 experiments/gen_fattree.py > $MIX/topo_fat_k4.txt

# Battery with cs6 compute: ~0.2 s/run x JIGSAW_RUNS 2 (+ congestion
# inflation) — background -t 0.9 covers it with margin; analyze.py's
# steady-state guard (--prefix e2e_) verifies.
write_config () { # $1 = scenario name, $2 = flow file
	sed -e "s|TOPOLOGY_FILE .*|TOPOLOGY_FILE mix/jigsaw/topo_fat_k4.txt|" \
	    -e "s|FLOW_FILE .*|FLOW_FILE $2|" \
	    -e "s|TRACE_OUTPUT_FILE .*|TRACE_OUTPUT_FILE mix/jigsaw/exp_$1_mix.tr|" \
	    -e "s|FCT_OUTPUT_FILE .*|FCT_OUTPUT_FILE mix/jigsaw/exp_$1_fct.txt|" \
	    -e "s|PFC_OUTPUT_FILE .*|PFC_OUTPUT_FILE mix/jigsaw/exp_$1_pfc.txt|" \
	    -e "s|QLEN_MON_FILE .*|QLEN_MON_FILE mix/jigsaw/exp_$1_qlen.txt|" \
	    -e "s|JIGSAW_TRACE_FILE .*|JIGSAW_TRACE_FILE mix/jigsaw/trace_vortex.txt|" \
	    -e "s|JIGSAW_OUTPUT_FILE .*|JIGSAW_OUTPUT_FILE mix/jigsaw/exp_$1_events.txt|" \
	    -e "s|JIGSAW_HOST_NODE .*|JIGSAW_HOST_NODE 0|" \
	    -e "s|JIGSAW_DEVICE_NODE .*|JIGSAW_DEVICE_NODE 15|" \
	    -e "s|JIGSAW_RUNS .*|JIGSAW_RUNS 2|" \
	    -e "s|JIGSAW_START_S .*|JIGSAW_START_S 2.01|" \
	    -e "s|JIGSAW_COMPUTE_NS_PER_CYCLE .*|JIGSAW_COMPUTE_NS_PER_CYCLE $COMPUTE_NS_PER_CYCLE|" \
	    -e "s|SIMULATOR_STOP_TIME .*|SIMULATOR_STOP_TIME 4.50|" \
	    $MIX/config_calib.txt > $MIX/config_exp_$1.txt
	grep -q "JIGSAW_COMPUTE_NS_PER_CYCLE" $MIX/config_exp_$1.txt || \
		sed -i "/^JIGSAW_RUNS/a JIGSAW_COMPUTE_NS_PER_CYCLE $COMPUTE_NS_PER_CYCLE" $MIX/config_exp_$1.txt
}

# Scenarios run in PARALLEL (PAR at a time, default 4) by invoking the
# built ns-3 binary directly (validated byte-identical to ./waf --run;
# waf's lock would serialize concurrent runs). Existing non-empty
# outputs are SKIPPED, so an interrupted campaign resumes where it
# left off. If sources changed, run `python2 ./waf` once first.
PAR="${PAR:-4}"

run_one () { # $1 = scenario name (backgrounded by the caller)
	echo "=== scenario $1: started ==="
	(cd $SIM && LD_LIBRARY_PATH=build ./build/scratch/jigsaw \
		"mix/jigsaw/config_exp_$1.txt" \
		> "mix/jigsaw/log_$1.txt" 2>&1)
	echo "=== scenario $1: done ($(tail -2 $MIX/log_$1.txt | head -1)) ==="
}

launch () { # $1 = scenario name — skip finished, cap concurrency
	if [ -s "$MIX/exp_$1_events.txt" ]; then
		echo "=== scenario $1: skipped (output exists) ==="
		return
	fi
	while [ "$(jobs -r | wc -l)" -ge "$PAR" ]; do wait -n; done
	run_one "$1" &
}

write_config e2e_load0 mix/jigsaw/flow_none.txt
launch e2e_load0

for L in $LOADS; do
	for S in $SEEDS; do
		python2 experiments/gen_background.py \
			-c traffic_gen/WebSearch_distribution.txt \
			--hosts $BG_HOSTS -l 0.$L -b 100G -t 0.9 --seed $S \
			-o $MIX/bg_e2e_load${L}_s${S}.txt
		write_config e2e_load${L}_s${S} mix/jigsaw/bg_e2e_load${L}_s${S}.txt
		launch e2e_load${L}_s${S}
	done
done
wait

echo "=== done; analyze with: python3 experiments/analyze.py --prefix e2e_ ==="
