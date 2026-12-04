# ThinkForge Experimental Validation Summary

## Experiment 3: Solver Benchmark

| scenario                   | strategy               |   cost_j |   throughput_pph |   avg_wait_s |   max_queue |   energy_per_part_wh |
|:---------------------------|:-----------------------|---------:|-----------------:|-------------:|------------:|---------------------:|
| Normal Operation           | FIFO (Baseline)        |   1      |           211.44 |      1050.67 |         315 |                25.26 |
| Normal Operation           | SPT (Heuristic)        |   0.8417 |           250.59 |       710.53 |         243 |                21.93 |
| Normal Operation           | DEAP Genetic Algorithm |   0.7245 |           248.21 |        24.3  |          15 |                20    |
| Normal Operation           | OR-Tools CP-SAT        |   0.7289 |           249.07 |        69.05 |          44 |                19.94 |
| Station 2 Breakdown (600s) | FIFO (Baseline)        |   1      |           197.7  |      1201.32 |         349 |                25.58 |
| Station 2 Breakdown (600s) | SPT (Heuristic)        |   0.8513 |           231.37 |       839.78 |         285 |                22.26 |
| Station 2 Breakdown (600s) | DEAP Genetic Algorithm |   0.7361 |           230.16 |       100.61 |          42 |                20.28 |
| Station 2 Breakdown (600s) | OR-Tools CP-SAT        |   0.751  |           230.21 |       210.81 |          86 |                20.27 |

## Experiment 2: Digital Twin Prediction Error (Mean over 5 Seeds)

- **Throughput Error:** 0.07%
- **Energy Error:** 0.06%
- **Makespan Error:** 0.07%

## Experiment 4: Demand Surge Adaptation

|   order_size |   fifo_throughput |   ga_throughput |   throughput_gain_pct |   fifo_energy_wh |   ga_energy_wh |   energy_saved_pct |   ga_wait_s |   plc_speed_mm_s |
|-------------:|------------------:|----------------:|----------------------:|-----------------:|---------------:|-------------------:|------------:|-----------------:|
|          300 |            210.6  |          244.86 |                 16.27 |            25.31 |          20.19 |              20.23 |        9.74 |              113 |
|          500 |            211.44 |          248.2  |                 17.39 |            25.26 |          20    |              20.82 |       22.66 |              100 |
