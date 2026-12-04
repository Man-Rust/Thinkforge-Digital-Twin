# ThinkForge Experimental Validation Summary

## Experiment 3: Solver Benchmark

| scenario                   | strategy               |   cost_j |   runtime_s |   throughput_pph |   avg_wait_s |   max_queue |   energy_per_part_wh |
|:---------------------------|:-----------------------|---------:|------------:|-----------------:|-------------:|------------:|---------------------:|
| Normal Operation           | FIFO (Baseline)        |   1      |      0.0155 |           211.44 |      1050.67 |         315 |                25.26 |
| Normal Operation           | SPT (Heuristic)        |   0.8417 |      0.0152 |           250.59 |       710.53 |         243 |                21.93 |
| Normal Operation           | DEAP Genetic Algorithm |   0.7243 |     18.1174 |           248.2  |        22.66 |          14 |                20    |
| Normal Operation           | OR-Tools CP-SAT        |   0.7289 |      1.2321 |           249.07 |        69.05 |          44 |                19.94 |
| Station 2 Breakdown (600s) | FIFO (Baseline)        |   1      |      0.0148 |           197.7  |      1201.32 |         349 |                25.58 |
| Station 2 Breakdown (600s) | SPT (Heuristic)        |   0.8513 |      0.0151 |           231.37 |       839.78 |         285 |                22.26 |
| Station 2 Breakdown (600s) | DEAP Genetic Algorithm |   0.7366 |     17.2578 |           229.8  |        95.33 |          42 |                20.33 |
| Station 2 Breakdown (600s) | OR-Tools CP-SAT        |   0.751  |      1.1712 |           230.21 |       210.81 |          86 |                20.27 |

## Experiment 2: Digital Twin Prediction Error (Mean over 5 Seeds)

- **Throughput Error:** 0.07%
- **Energy Error:** 0.07%
- **Makespan Error:** 0.07%

## Experiment 4: Closed-Loop Safety & Recovery

_Executed jointly on Master Demo Host once OpenPLC Runtime (`plc/`), Bridge (`bridge/`), and HMI (`dashboard/`) are merged._

## Experiment 5 (Bonus): Demand Surge Adaptation

|   order_size |   fifo_throughput |   ga_throughput |   throughput_gain_pct |   fifo_energy_wh |   ga_energy_wh |   energy_saved_pct |   ga_wait_s |   plc_speed_mm_s |
|-------------:|------------------:|----------------:|----------------------:|-----------------:|---------------:|-------------------:|------------:|-----------------:|
|          300 |            210.6  |          246.73 |                 17.16 |            25.31 |          20.09 |              20.62 |       19.1  |              113 |
|          500 |            211.44 |          248.2  |                 17.39 |            25.26 |          20    |              20.82 |       22.66 |              100 |
