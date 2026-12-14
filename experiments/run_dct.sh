#!/usr/bin/env bash
# JigSaw DCT benchmark — synthetic DMA-completion-time sweep + incast.
#
# The DCT benchmark replaces app traces with synthetic operation classes
# (mmio ping, h2d/d2h DMA of 4K..1M) replayed with their real dependent
# chains; see gen_dct_trace.py. Same fat-tree, cross-pod placement, load
# levels, seeds, and incast pattern as run_experiments.sh, with a LONGER
# background window (-t 0.5 / incast -d 0.8): the DCT battery moves more
# payload than the app traces, and every measured op must complete inside
# steady-state congestion (analyze_dct.py verifies this).
#
# Run inside nix-shell (needs python2 for waf/generators):
#   nix-shell --run "experiments/run_dct.sh [loads...]"
#   SEEDS="1 2 3" nix-shell --run "experiments/run_dct.sh 30 50 70 90"
#   PARALLEL=1 nix-shell --run "experiments/run_dct.sh"   (all scenarios at once)
#
# Outputs per scenario: mix/jigsaw/exp_dct_<scenario>_events.txt.
# Analyze with: python3 experiments/analyze_dct.py
set -e
cd "$(dirname "$0")/.."
SIM=simulation
MIX=$SIM/mix/jigsaw
LOADS="${@:-30 50 70 90}"
SEEDS="${SEEDS:-1 2 3}"
REPS="${REPS:-50}"
BG_HOSTS="1,2,3,4,5,6,7,8,9,10,11,12,13,14"

python2 experiments/gen_fattree.py > $MIX/topo_fat_k4.txt
python2 experiments/gen_dct_trace.py -r $REPS -o $MIX/trace_dct.txt

# Periodic incast WITH GAPS: 12 x 4 MiB (48 MiB aggregate > 32 MB shared
# buffer, so PFC pause propagation genuinely engages per burst) every
# 12 ms — ~3.8 ms drain + ~8 ms gap at 100 G. The 4 ms period used by
# run_experiments.sh saturates the victim link CONTINUOUSLY (demand ~=
# link rate), which blacks out the wire for the whole storm; the battery
# then completes after the storm and per-op percentiles measure mostly
# uncongested samples (analyze_dct.py's guard catches this). The gapped
# variant is the classic incast: ops in gaps are untouched, ops
# overlapping a burst stall for up to its drain time.
# 0.8 s of bursts + a 12-run battery (vs 3 elsewhere): the periodic
# incast is cheap to simulate and per-class tails need dense sampling
# (600 samples/class); the analyzers join the baseline by (rep, event) —
# exact because the idle fabric is deterministic — so extra runs need no
# matching baseline runs.
python2 experiments/gen_incast.py -m 12 -s 4194304 -p 0.012 -t 2.0 -d 0.8 \
	--target 14 -o $MIX/bg_dct_incast.txt

# Saturating storm variant (blackout bound, reported as stall/blackout
# characterization only — see analyze_dct.py note): bursts every 4 ms
# for 0.8 s.
python2 experiments/gen_incast.py -m 12 -s 4194304 -p 0.004 -t 2.0 -d 0.8 \
	--target 14 -o $MIX/bg_dct_incastsat.txt

write_config () { # $1 = scenario name, $2 = flow file
	sed -e "s|TOPOLOGY_FILE .*|TOPOLOGY_FILE mix/jigsaw/topo_fat_k4.txt|" \
	    -e "s|FLOW_FILE .*|FLOW_FILE $2|" \
	    -e "s|TRACE_OUTPUT_FILE .*|TRACE_OUTPUT_FILE mix/jigsaw/exp_$1_mix.tr|" \
	    -e "s|FCT_OUTPUT_FILE .*|FCT_OUTPUT_FILE mix/jigsaw/exp_$1_fct.txt|" \
	    -e "s|PFC_OUTPUT_FILE .*|PFC_OUTPUT_FILE mix/jigsaw/exp_$1_pfc.txt|" \
	    -e "s|QLEN_MON_FILE .*|QLEN_MON_FILE mix/jigsaw/exp_$1_qlen.txt|" \
	    -e "s|JIGSAW_TRACE_FILE .*|JIGSAW_TRACE_FILE mix/jigsaw/trace_dct.txt|" \
	    -e "s|JIGSAW_OUTPUT_FILE .*|JIGSAW_OUTPUT_FILE mix/jigsaw/exp_$1_events.txt|" \
	    -e "s|JIGSAW_HOST_NODE .*|JIGSAW_HOST_NODE 0|" \
	    -e "s|JIGSAW_DEVICE_NODE .*|JIGSAW_DEVICE_NODE 15|" \
	    -e "s|JIGSAW_RUNS .*|JIGSAW_RUNS 3|" \
	    -e "s|JIGSAW_START_S .*|JIGSAW_START_S 2.01|" \
	    -e "s|SIMULATOR_STOP_TIME .*|SIMULATOR_STOP_TIME 4.00|" \
	    $MIX/config_calib.txt > $MIX/config_exp_$1.txt
}

# PARALLEL=1 runs all scenarios at once (they are independent and their
# backgrounds are seeded), calling the built binary directly as run_a2.sh
# does; waf --run takes a lock and would serialize them.
run_one () { # $1 = scenario name
	if [ "${PARALLEL:-0}" = 1 ]; then
		echo "=== scenario $1: started ==="
		( cd $SIM && LD_LIBRARY_PATH=build ./build/scratch/jigsaw \
			"mix/jigsaw/config_exp_$1.txt" > "mix/jigsaw/log_$1.txt" 2>&1
		  echo "=== scenario $1: done ($(tail -2 mix/jigsaw/log_$1.txt | head -1)) ===" ) &
		return
	fi
	echo "=== scenario $1 ==="
	(cd $SIM && python2 ./waf --run "scratch/jigsaw mix/jigsaw/config_exp_$1.txt" 2>&1 | tail -2)
}

# baseline: no background
write_config dct_load0 mix/jigsaw/flow_none.txt
run_one dct_load0

for L in $LOADS; do
	for S in $SEEDS; do
		python2 experiments/gen_background.py \
			-c traffic_gen/WebSearch_distribution.txt \
			--hosts $BG_HOSTS -l 0.$L -b 100G -t 0.5 --seed $S \
			-o $MIX/bg_dct_load${L}_s${S}.txt
		write_config dct_load${L}_s${S} mix/jigsaw/bg_dct_load${L}_s${S}.txt
		run_one dct_load${L}_s${S}
	done
done

write_config dct_incast mix/jigsaw/bg_dct_incast.txt
sed -i "s|JIGSAW_RUNS .*|JIGSAW_RUNS 12|" $MIX/config_exp_dct_incast.txt
run_one dct_incast

write_config dct_incastsat mix/jigsaw/bg_dct_incastsat.txt
run_one dct_incastsat

wait
echo "=== done; analyze with: python3 experiments/analyze_dct.py ==="
