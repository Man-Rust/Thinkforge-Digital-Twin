# Phase E Experiments

## Method and reproducibility

Experiments 1–5 were run by `experiments/run_phase_e.py` through the repository's
existing `sim.factory`, `optimizer.baselines`, `optimizer.ga_deap` and
`optimizer.ortools_solver` functions. The runner requires a new output
directory and refuses to overwrite an existing one. It reads the shared
`data/order_500.csv` and does not rewrite it.

Configuration: seed 42, 500 parts, conveyor baseline 0.35 m/s, deterministic
simulation (`noise=False`), DEAP population 28 for 30 generations and the
existing 5 s OR-Tools time limit. Experiment 5 injects an S2 fault window from
2000 to 2600 simulated seconds. Throughput, makespan, waiting time, utilization,
downtime and energy are model outputs. Local solver runtime is recorded
separately. Each strategy/scenario is one run; no average or confidence
interval is implied.

The generated files are in
`experiments/results/phase_e_20261206/`: combined and per-experiment CSVs,
`summary.md`, `run_manifest.json`, `comparison_kpis.png` and
`ga_convergence.png`. Manifest records the order-file SHA-256 and repository
revision.

To reproduce, choose a new directory each time:

```powershell
python experiments/run_phase_e.py `
  --output-dir experiments/results/phase_e_repro_20261206_02 `
  --seed 42 --ga-population 28 --ga-generations 30
```

## Experiments 1–4: normal operation

| ID / method | Objective | Throughput (parts/h) | Makespan (s) | Avg wait (s) | Utilization (%) | Downtime (s) | Energy/part (Wh) | Throughput vs FIFO | Energy reduction vs FIFO |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| EXP01 FIFO | Baseline with the fixed order | 211.44 | 8513.14 | 1050.67 | 55.33 | 0.00 | 25.26 | — | — |
| EXP02 SPT | Reorder by total route duration | 250.59 | 7183.14 | 710.53 | 59.41 | 0.00 | 21.93 | +18.516% | 13.183% |
| EXP03 DEAP GA | Minimize the existing normalized objective | 248.18 | 7252.78 | 18.86 | 59.01 | 0.00 | 20.11 | +17.376% | 20.388% |
| EXP04 OR-Tools CP-SAT | Solve the existing scheduling model | 243.94 | 7379.00 | 192.09 | 57.84 | 0.00 | 20.05 | +15.371% | 20.625% |

## Experiment 5: S2 breakdown scenario

| Method | Throughput (parts/h) | Makespan (s) | Avg wait (s) | Utilization (%) | Downtime (s) | Energy/part (Wh) | Throughput vs FIFO | Energy reduction vs FIFO |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| FIFO baseline | 197.70 | 9104.71 | 1201.32 | 51.74 | 591.57 | 25.58 | — | — |
| SPT | 231.37 | 7779.71 | 839.78 | 54.86 | 596.57 | 22.26 | +17.031% | 12.979% |
| DEAP GA | 229.40 | 7846.53 | 91.39 | 54.49 | 584.55 | 20.41 | +16.034% | 20.211% |
| OR-Tools CP-SAT | 225.82 | 7971.00 | 326.28 | 53.54 | 592.00 | 20.38 | +14.224% | 20.328% |

Downtime is recorded by the simulator only when a part reaches S2 while the
configured fault window is active. The results do not represent measured plant
performance.

## Experiment 6: PLC safety proof

Experiment 6 is a command-and-response safety proof, not a production KPI
simulation. Throughput, makespan, waiting time, utilization, downtime, energy
and baseline comparisons are **N/A** for both runs.

| Evidence | Backend | Steps | Observed sequence | Final state |
|---|---|---:|---|---|
| `exp06_mock_plc_safety.csv/.json` | Mock PLC | 6/6 PASS | Start; accept 250 mm/s; reject 900 mm/s while retaining 250; S2 stop; deliberate recovery; E-stop stop and restart required | Start 0, conveyor 0, 250 mm/s, E-stop 0, S2 0 |
| `exp06_openplc_safety.csv/.json` | OpenPLC v4.4.0 | 6/6 PASS | Same six steps against the running OpenPLC software runtime | Start 0, conveyor 0, 250 mm/s, E-stop 0, S2 0 |
| `exp06_openplc_safety_post_socket_reuse.csv/.json` | OpenPLC v4.4.0, after persistent TCP change | 6/6 PASS | Repeated the same proof through `run_demo.py --mode openplc` after the bridge connection-reuse fix | Start 0, conveyor 0, 250 mm/s, E-stop 0, S2 0 |

OpenPLC results are based on an actual OpenPLC runtime and are kept separate
from Mock results. The Modbus contract remained unchanged. See
`docs/PHASE_E_RUNTIME_EVIDENCE.md` for the host-port conflict and runtime
topology.

## Interpretation

SPT had the highest throughput in the single normal-operation run; GA had the
lowest average wait; OR-Tools had the lowest energy per part. These are
comparisons within the deterministic model and fixed order. Do not describe
them as validated production improvements or generalize them beyond this run.
