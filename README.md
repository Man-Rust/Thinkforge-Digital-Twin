# ThinkForge — AI-Driven Digital Twin for Smart Manufacturing

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![OpenPLC](https://img.shields.io/badge/PLC-OpenPLC%20v4%20(IEC%2061131--3)-009999)
![SimPy](https://img.shields.io/badge/Digital%20Twin-SimPy-2E7D32)
![Optimization](https://img.shields.io/badge/Optimization-DEAP%20GA%20%7C%20OR--Tools%20CP--SAT-EA4335)
![Protocol](https://img.shields.io/badge/Protocol-Modbus%20TCP-F57C00)
![License](https://img.shields.io/badge/License-MIT-blue)

A **Software-in-the-Loop (Virtual Commissioning)** cyber-physical smart manufacturing cell that closes the full Industry 4.0 loop:

> **SENSE → MODEL → SIMULATE → OPTIMIZE → ACT → MEASURE**

**ThinkForge** couples a software **OpenPLC v4** controller (IEC 61131-3 Structured Text over Modbus TCP) with the existing fast-forward **SimPy** batch model, a real-time live cell, scheduling optimization (**DEAP Genetic Algorithm**, **Google OR-Tools CP-SAT**, FIFO and SPT), an event-level **SQLite WAL** historian, an ISA-101-style **SCADA** dashboard, the preserved **Streamlit** interface, and a read-only **Webots** 3D factory visualizer.

---

## Project characteristics

- The fast-forward SimPy batch simulator remains separate from the deterministic real-time live cell.
- The optimizer produces proposals; the PLC accepts or rejects them under the frozen `100–600 mm/s` safety limit.
- The SCADA gateway owns one synchronized PLC poller, a queued part-completion pulse worker and a 10 Hz WebSocket feed.
- Webots reads the shared SQLite historian and animates representative products; it does not mirror each live-cell part coordinate.
- Phase E results are documented in `docs/EXPERIMENTS.md`. They are single-seed software simulation outputs, not plant production measurements. Mock PLC and OpenPLC safety evidence are reported separately.

---

## System Architecture

```mermaid
flowchart LR
    subgraph Cell["Virtual Manufacturing Cell"]
        W["Webots 3D Conveyor & 3-Station Cell"]
        S["Stochastic Cell Simulator (SimPy)"]
    end

    subgraph Control["Deterministic Control Layer"]
        PLC["OpenPLC v4 Runtime (IEC 61131-3 ST)<br/>E-Stop | Fault Interlock | Speed Validation and Rejection (100-600 mm/s)"]
    end

    subgraph Integration["Industrial Bridge & Historian"]
        BR["Modbus TCP Bridge (pyModbusTCP :1502)"]
        DB[("SQLite Historian (WAL Mode)")]
    end

    subgraph Intelligence["Shadow Digital Twin & AI Optimizer"]
        DT["Fast-Forward SimPy Shadow Twin"]
        OPT["DEAP Genetic Algorithm / OR-Tools CP-SAT<br/>min J = αT + βE + γW + δD"]
    end

    subgraph Interface["Operator HMI"]
        HMI["ISA-101 SCADA + Preserved Streamlit HMI"]
    end

    PLC <-->|"Modbus Coils & Holding Regs"| BR
    BR -->|"Live State & Speed"| W
    BR <-->|"Telemetry & Events"| DB
    DB -->|"Current Cell State"| DT
    DT <-->|"Fast-Forward Eval"| OPT
    OPT -->|"AI_Proposed_Speed + Apply Cmd"| BR
    HMI <-->|"Start/Stop, E-Stop, S2 Fault, Trigger GA"| BR
    DB -->|"KPIs & Plots"| HMI
```

## Run the local demo

Install dependencies and run the read-only setup check:

```powershell
python -m pip install -r requirements.txt
python run_demo.py --mode check
```

Start the Mock PLC with the SCADA dashboard. Choose free local ports; the
values below were exercised during Phase E:

```powershell
$sharedDb = Join-Path $env:TEMP 'thinkforge-demo-mock.db'
$env:THINKFORGE_MODBUS_PORT = '21506'
python run_demo.py --mode mock --ui scada --port 18083 --db-path $sharedDb
```

Open `http://127.0.0.1:18083/` and stop the launcher with `Ctrl+C`.

For OpenPLC on a machine where Docker's Linux engine is available and host
port `1502` is free:

```powershell
docker compose -f plc/docker-compose.yml up -d
python run_demo.py --mode openplc --ui scada --port 8080
```

Use `--ui streamlit` to launch the preserved Streamlit HMI. See
[`docs/INTEGRATION_GUIDE.md`](docs/INTEGRATION_GUIDE.md) for alternate-port,
Webots and troubleshooting instructions. Read [`docs/OPERATOR_GUIDE.md`](docs/OPERATOR_GUIDE.md)
before the live safety demonstration.
