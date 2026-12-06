# Phase E measured simulation results

These rows are fresh outputs from `sim.factory` and the existing optimizer functions. They are software simulation results, not production measurements. The PLC safety proof is recorded separately by `run_phase_e_safety.py`; it is not a simulation KPI experiment.

- Seed: `42`; order: `data/order_500.csv`; part count: `500`.
- DEAP settings: population `28`, generations `30`. OR-Tools uses the repository's 5 s CP-SAT time limit.
- Baselines within each scenario use FIFO at 0.35 m/s. Deltas are calculated from that scenario's FIFO row.
- No means or confidence intervals are implied; each strategy is a single fixed-seed run over the shared order.

## Comparison table

| experiment_id        | scenario                                   | strategy               |   throughput_pph |   makespan_s |   avg_wait_s |   utilization_pct |   downtime_s |   energy_per_part_wh |   throughput_delta_pct_vs_fifo |   energy_per_part_reduction_pct_vs_fifo |
|:---------------------|:-------------------------------------------|:-----------------------|-----------------:|-------------:|-------------:|------------------:|-------------:|---------------------:|-------------------------------:|----------------------------------------:|
| EXP01_FIFO_BASELINE  | normal operation                           | FIFO (Baseline)        |           211.44 |      8513.14 |      1050.67 |             55.33 |         0    |                25.26 |                          0     |                                   0     |
| EXP02_SPT            | normal operation                           | SPT (Heuristic)        |           250.59 |      7183.14 |       710.53 |             59.41 |         0    |                21.93 |                         18.516 |                                  13.183 |
| EXP03_DEAP_GA        | normal operation                           | DEAP Genetic Algorithm |           248.18 |      7252.78 |        18.86 |             59.01 |         0    |                20.11 |                         17.376 |                                  20.388 |
| EXP04_ORTOOLS_CP_SAT | normal operation                           | OR-Tools CP-SAT        |           243.94 |      7379    |       192.09 |             57.84 |         0    |                20.05 |                         15.371 |                                  20.625 |
| EXP05_S2_BREAKDOWN   | S2 breakdown (2000–2600 simulated seconds) | FIFO (Baseline)        |           197.7  |      9104.71 |      1201.32 |             51.74 |       591.57 |                25.58 |                          0     |                                   0     |
| EXP05_S2_BREAKDOWN   | S2 breakdown (2000–2600 simulated seconds) | SPT (Heuristic)        |           231.37 |      7779.71 |       839.78 |             54.86 |       596.57 |                22.26 |                         17.031 |                                  12.979 |
| EXP05_S2_BREAKDOWN   | S2 breakdown (2000–2600 simulated seconds) | DEAP Genetic Algorithm |           229.4  |      7846.53 |        91.39 |             54.49 |       584.55 |                20.41 |                         16.034 |                                  20.211 |
| EXP05_S2_BREAKDOWN   | S2 breakdown (2000–2600 simulated seconds) | OR-Tools CP-SAT        |           225.82 |      7971    |       326.28 |             53.54 |       592    |                20.38 |                         14.224 |                                  20.328 |

## Interpretation limits

The reported utilization, waiting time, makespan, downtime and energy are outputs of this repository's deterministic SimPy model. The Station 2 fault is injected in simulated time from 2000 to 2600 seconds; the simulator records downtime only if a part reaches S2 while the configured window is active. Solver runtime is local wall-clock time and is recorded separately from simulated makespan.
