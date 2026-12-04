# ThinkForge — AI-Driven Digital Twin for Smart Manufacturing

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![OpenPLC](https://img.shields.io/badge/PLC-OpenPLC%20v4%20(IEC%2061131--3)-009999)
![SimPy](https://img.shields.io/badge/Digital%20Twin-SimPy-2E7D32)
![Optimization](https://img.shields.io/badge/Optimization-DEAP%20GA%20%7C%20OR--Tools%20CP--SAT-EA4335)
![Protocol](https://img.shields.io/badge/Protocol-Modbus%20TCP-F57C00)
![License](https://img.shields.io/badge/License-MIT-blue)

A **Software-in-the-Loop (Virtual Commissioning)** cyber-physical smart manufacturing cell that closes the full Industry 4.0 loop:

> **SENSE → MODEL → SIMULATE → OPTIMIZE → ACT → MEASURE**

Instead of relying on static factory rules or a standalone ML script, **ThinkForge** couples a deterministic **OpenPLC v4** controller (IEC 61131-3 Structured Text over Modbus TCP) with a fast-forward **SimPy Shadow Digital Twin**, multi-objective AI optimization (**DEAP Genetic Algorithm** and **Google OR-Tools CP-SAT**), an event-level **SQLite** historian, an interactive **Streamlit** HMI, and a **Webots** 3D factory visualizer.

---

## Key Highlights

- **+17.39% Throughput & -20.82% Energy/Part** over conventional FIFO control on a 500-part mixed production batch (`A`, `B`, `C`).
- **-97.69% Average Queue Waiting Time** (`1050.67 s → 24.30 s`) and **-95.24% Peak Queue Buildup** (`315 → 15` parts) by jointly optimizing product batching, PLC conveyor speed, and release pacing.
- **Fault-Resilient Recovery:** Under a 600-second Station 2 breakdown, DEAP GA improves throughput by **+16.42%** while slashing queue wait time by **91.63%** vs. FIFO (and **52.3%** vs. OR-Tools CP-SAT).
- **Validated Digital Twin Fidelity:** **< 0.1% Mean Absolute Percentage Error** across throughput (`0.07%`), energy (`0.06%`), and makespan (`0.07%`) against a stochastic ($\pm 5\%$ jitter) virtual cell over 5 seeds.
- **Deterministic Safety Isolation:** AI operates strictly at the supervisory layer. OpenPLC interlocks stop the conveyor on E-Stop or Station 2 faults. Speed commands outside `100–600 mm/s` are rejected, and the previous safe speed is retained; unsafe values are never clamped into range.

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
        HMI["Streamlit Dashboard + Fault Injection"]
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

Install dependencies, then start the complete stack with the Mock PLC:

```powershell
python -m pip install -r requirements.txt
python run_demo.py --mode mock
```

The default ports are Modbus `1502` and Streamlit `8501`. To use alternate
ports, set `THINKFORGE_MODBUS_PORT` and `STREAMLIT_SERVER_PORT` before launching;
the same Modbus override is used by the mock PLC, bridge, and dashboard.

```powershell
$env:THINKFORGE_MODBUS_PORT = "15502"
$env:STREAMLIT_SERVER_PORT = "18501"
python run_demo.py --mode mock
```
