# ThinkForge Architecture

## System boundary

ThinkForge is a software-in-the-loop manufacturing cell. The real-time SCADA
path, batch simulator, optimizer, PLC, historian and Webots viewer are separate
components with explicit boundaries:

```mermaid
flowchart LR
    UI[ISA-101 SCADA browser] <-->|REST + WebSocket| GW[Starlette / Uvicorn]
    GW <-->|Modbus TCP, frozen map| PLC[OpenPLC runtime or Mock PLC]
    GW -->|250 ms telemetry + events| DB[(SQLite WAL historian)]
    GW -->|PLC snapshot, 20 Hz| LIVE[LiveCellSimulator]
    LIVE -->|completion callback| PULSE[Queued pulse worker]
    PULSE -->|coil 10 rising edge| PLC
    GW -->|batch evaluate| OPT[Existing optimizer API]
    OPT --> SIM[Existing SimPy batch model]
    VIS[Webots Supervisor] -->|read latest telemetry| DB
    LEG[Existing Streamlit HMI] <-->|legacy bridge path| DB
```

`run_demo.py` is the supported launcher. SCADA mode owns its PLC poller and
historian writes. Do not start `bridge/plc_bridge.py` alongside SCADA. The
legacy Streamlit mode remains available and keeps its existing bridge path.

## Component responsibilities

| Component | Responsibility |
|---|---|
| `sim/factory.py` | Fast-forward SimPy model used for batch KPI evaluation. |
| `sim/live_cell.py` | Deterministic real-time cell, queues, work-in-progress, changeovers, utilization and live metrics. It does not perform Modbus I/O. |
| `optimizer/` | Existing FIFO/SPT baselines, DEAP GA and OR-Tools CP-SAT. It produces proposals; it does not bypass PLC checks. |
| `bridge/plc_bridge.py` | Reads and writes the frozen Modbus contract. Writes the proposed speed register before the apply coil. |
| `bridge/mock_plc.py` | Deterministic software PLC for demonstrations and tests. It is not OpenPLC evidence. |
| `plc/main_plc.st` | Software OpenPLC implementation of the same coil/register contract and safety behavior. |
| `scada/server.py` | REST and WebSocket server, one synchronized PLC client, 250 ms poller, live cell thread, queued completion pulses and historian integration. |
| `scada/static/` | No-build ISA-101-style dashboard and live factory canvas. The client sends commands only through REST; the PLC remains the safety authority. |
| `data/db.py` | Existing SQLite WAL schema and accessors for telemetry, events and optimizer runs. |
| `visual/controllers/webots_controller/` | Read-only historian consumer that animates representative products and mirrors PLC status. |
| `dashboard/app.py` | Preserved Streamlit interface. |

## Update rates and state ownership

- The SCADA PLC poller samples at 250 ms and records telemetry and state
  transitions.
- The live cell advances at 20 Hz. Its `time_scale` choices are 1, 5, 10 and
  20 simulated seconds per wall-clock second.
- `/ws/live` publishes a snapshot every 100 ms (10 Hz).
- The browser renders the latest received frame; browser refresh rate is not a
  PLC or historian sampling guarantee.
- PLC coils/registers own authoritative start, interlock, active-speed and
  production-count state. The live cell and Webots consume that state.

## REST surface

| Method and route | Purpose |
|---|---|
| `GET /` | Serve the dashboard. |
| `GET /api/health` | Service mode, PLC connection, contract metadata and worker state. |
| `POST /api/plc/start` | Request `System_Start`; rejected while an interlock input is active. |
| `POST /api/plc/stop` | Set `System_Start` low. |
| `POST /api/plc/estop` | Body `{"active": true\|false}`; activate or clear E-stop. Clearing does not restart. |
| `POST /api/plc/fault-s2` | Body `{"active": true\|false}`; set or clear the Station 2 fault input. |
| `POST /api/plc/speed` | Body `{"speed_mm_s": integer}`; propose a value to the PLC and return accepted/rejected state. |
| `POST /api/cell/control` | Set live-cell time scale/noise or reset a batch. |
| `POST /api/optimizer/run` | Body selects `ga`, `ortools`, `spt` or `fifo`; optional S2 scenario and optional PLC application. |
| `POST /api/exp4/run` | Start the six-step live PLC safety proof. |
| `GET /api/experiments` | Return existing experiment CSV tables when present. |
| `GET /results/{filename}` | Serve an existing `plot_*.png` result only. |
| `WS /ws/live` | Stream the live dashboard frame. |

The dashboard API does not replace or rename the existing batch simulation or
optimizer functions.

## WebSocket message

Each `/ws/live` JSON frame has four top-level keys:

```json
{
  "plc": {
    "plc_connected": true,
    "backend_mode": "mock",
    "coils": {
      "System_Start": false,
      "Conveyor_Run": false,
      "AI_Apply_Cmd": false,
      "AI_Speed_Rejected": false,
      "E_Stop": false,
      "Fault_S2": false,
      "Part_Exit_Pulse": false
    },
    "holding_registers": {
      "AI_Proposed_Speed": 350,
      "Active_Speed": 350,
      "Production_Count": 0
    }
  },
  "cell": {},
  "history": [],
  "events": []
}
```

`cell` contains live part/station/queue and KPI state. `history` contains the
most recent 120 telemetry samples and `events` the most recent 30 historian
events. Numeric example values above illustrate message shape only.

## Historian and Webots boundary

The existing `telemetry`, `events` and `optimizer_runs` tables are retained.
SCADA uses `--db-path`; the Webots controller uses
`THINKFORGE_DB_PATH` at import time. Set both to the same absolute SQLite path
before launching each process when using an isolated demo database.

The Webots controller reads the latest telemetry row. Its moving products are
representative animation nodes, not the individual part coordinates or queue
positions from `LiveCellSimulator`. The current controller console prints the
repository default DB path literally; when `THINKFORGE_DB_PATH` overrides that
path, this log line can be misleading. The visible label and historian sample
must be compared during an isolated-database demo.

## Safety boundary

This is a software demonstration, not a certified safety system. `E_Stop` and
`Fault_S2` latch the conveyor off. Recovery requires clearing the inputs,
holding `System_Start` low for a PLC scan, then making a deliberate start
request. The accepted speed interval is 100–600 mm/s. An invalid proposal such
as 900 mm/s is rejected and the previous safe `Active_Speed` is retained.
Webots is read-only; it does not write PLC outputs.
