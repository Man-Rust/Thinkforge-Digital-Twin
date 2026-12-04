# ThinkForge — Frozen Integration Contract

This document defines the locked interfaces between **Manan (`sim/`, `optimizer/`, `experiments/`)**, **Harshdeep (`bridge/`, `data/`, `dashboard/`)**, and **Krish (`plc/`, `visual/`)**.

---

## 1. Locked Technical Decisions
1. **SPT Rule:** Sorts parts by **total route processing time** ($S_1 + S_2 + S_3$: `C = 20s`, `A = 25s`, `B = 32s`), preserving arrival order on ties.
2. **Conveyor Geometry:** `2.0 m` per inter-station transfer segment; travel time $t = d / v$.
3. **Station 2 Changeover:** `4.0 s` tooling setup delay whenever product type changes (`A/B/C`). No initial setup penalty on part 1.
4. **Stochastic Noise Model:** Uniform $\pm 5\%$ processing and transfer jitter (`noise=True`), seeded for reproducibility.
5. **PLC Speed Safety:** Strict range validation (`100–600 mm/s`). Out-of-range commands (e.g., `900 mm/s`) must be **rejected** (`AI_Speed_Rejected = TRUE`) while preserving the previous safe `Active_Speed`—never saturated to `600 mm/s`.
6. **Unit Conversion Rule:** PLC/Modbus uses **`mm/s` (INT)**; SimPy uses **`m/s` (FLOAT)**. Always convert explicitly at the boundary (`m_s = mm_s / 1000.0`).

---

## 2. Shared Dataset (`data/order_500.csv`)
Already generated and committed on `main` (seeded `seed=42`, distribution `40% A / 30% B / 30% C`).

| Column | Type | Example |
| :--- | :--- | :--- |
| `part_id` | `int` (`1..500`) | `1` |
| `part_type` | `str` (`"A"`, `"B"`, `"C"`) | `"A"` |

---

## 3. Simulation & Optimizer Python APIs (Owned by Manan)

### Load or Generate Orders
```python
from sim.factory import load_order, generate_order

order = load_order()                       # Loads data/order_500.csv -> list[str]
custom = generate_order(n_parts=300, seed=42)
```

### Run Digital Twin Simulation
```python
from sim.factory import run_simulation

kpis = run_simulation(
    order=order,
    conveyor_speed_m_s=0.35,               # Valid PLC range: 0.10 to 0.60 m/s
    release_interval_s=None,               # Optional pacing (defaults to 1.5 / speed)
    noise=False,                           # False = Shadow Twin | True = Virtual Physical Cell
    seed=42,
    fault_s2_window=None,                  # Optional (start_s, end_s), e.g. (2000.0, 2600.0)
)
```

**Guaranteed KPI Output Dictionary:**
`makespan_s`, `throughput_pph`, `avg_wait_s`, `utilization_pct`, `s1_util_pct`, `s2_util_pct`, `s3_util_pct`, `max_queue`, `downtime_s`, `changeovers`, `energy_kwh`, `energy_per_part_wh`, `conveyor_speed_m_s`, `release_interval_s`.

### Trigger AI Optimization (Used by Harshdeep's Streamlit HMI)
```python
from optimizer import run_optimizer

res = run_optimizer(
    order=order,
    method="ga",                           # "ga" (DEAP) or "ortools" (CP-SAT)
    fault_s2_window=None,
)
# Returns:
# {
#   "fifo": <KPI dict>,
#   "optimized": <KPI dict>,
#   "best_speed_mm_s": int,                # Always in [100, 600]
#   "cost_j": float,
#   "strategy": str,
#   "sequence": list[str]
# }
```

---

## 4. Frozen Modbus TCP Contract (`config/contract.json`)
* **Endpoint:** `127.0.0.1:1502` (OpenPLC Docker maps host `1502` → container `502`).
* **Coils:** `0` (`System_Start`), `1` (`Conveyor_Run`), `2` (`AI_Apply_Cmd`), `3` (`AI_Speed_Rejected`), `8` (`E_Stop`), `9` (`Fault_S2`), `10` (`Part_Exit_Pulse`).
* **Holding Registers:** `1024` (`AI_Proposed_Speed`), `1025` (`Active_Speed`), `1026` (`Production_Count`).
* **Command Order:** Always write `AI_Proposed_Speed` (`1024`) **before** setting `AI_Apply_Cmd` (`2`) to `TRUE`.

---

## 5. Fault Recovery Procedure (Shared Across PLC, Bridge & HMI)
1. When `E_Stop` (`coil 8`) or `Fault_S2` (`coil 9`) goes `TRUE`, OpenPLC immediately forces `Conveyor_Run` (`coil 1`) to `FALSE`.
2. Recovery requires clearing the active fault coil, setting `System_Start` (`coil 0`) to `FALSE` for at least one PLC scan to reset the safety latch, then deliberately setting `System_Start` to `TRUE` through the HMI.
3. AI commands cannot clear faults or restart a halted conveyor.

---

## 6. Frozen SQLite WAL Historian (`data/db.py` -> `data/thinkforge.db`)

Enabled in `PRAGMA journal_mode=WAL` so the Modbus bridge, Streamlit HMI, and Krish's Webots controller can read/write concurrently without locking.

### Tables
* **`telemetry`** *(polled every 250 ms by `bridge/plc_bridge.py`)*:
  `id`, `ts` (UTC ISO-8601), `plc_connected`, `system_start`, `conveyor_run`, `active_speed_mm_s`, `proposed_speed_mm_s`, `production_count`, `e_stop`, `fault_s2`, `ai_speed_rejected`
* **`events`** *(logged on every state transition)*:
  `id`, `ts`, `event_type`, `severity`, `details`, `active_speed_mm_s`, `production_count`
* **`optimizer_runs`** *(logged when HMI runs DEAP GA or OR-Tools)*:
  `id`, `ts`, `strategy`, `cost_j`, `proposed_speed_mm_s`, `throughput_pph`, `energy_per_part_wh`, `avg_wait_s`, `max_queue`, `makespan_s`, `downtime_s`

### Webots Read Interface (For Krish's `visual/controllers/webots_controller/webots_controller.py`)
```python
from data.db import get_latest_telemetry

state = get_latest_telemetry()
if state is not None:
    running = bool(state["conveyor_run"])
    speed_m_s = state["active_speed_mm_s"] / 1000.0
    fault_s2 = bool(state["fault_s2"])
    e_stop = bool(state["e_stop"])
    prod_count = int(state["production_count"])
```
