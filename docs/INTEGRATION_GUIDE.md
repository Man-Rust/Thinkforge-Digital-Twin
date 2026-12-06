# Integration Guide

## Requirements

Use Python 3.11 or newer. Install the repository dependencies in a virtual
environment from the project root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install -r requirements-test.txt
python run_demo.py --mode check
```

`requirements-test.txt` adds test-only dependencies. The default Modbus
contract remains `127.0.0.1:1502`; check the listener before starting a Mock
PLC. Never attach Mock mode to an unidentified listener.

## Mock PLC with SCADA

Choose a free Modbus port, HTTP port and isolated database. `run_demo.py` starts
the Mock PLC and SCADA server and passes the same database path to SCADA and
child processes:

```powershell
$sharedDb = Join-Path $env:TEMP 'thinkforge-demo-mock.db'
$env:THINKFORGE_MODBUS_PORT = '21504'
python run_demo.py --mode mock --ui scada --port 18083 --db-path $sharedDb
```

Open `http://127.0.0.1:18083/`. Stop this launcher with `Ctrl+C`; it stops only
the Mock PLC and SCADA processes that it started.

## OpenPLC with SCADA

On a workstation where Docker Desktop's Linux engine is available and port
1502 is free, the repository Compose file publishes the runtime Modbus service
on host port 1502:

```powershell
docker compose -f plc/docker-compose.yml up -d
python run_demo.py --mode openplc --ui scada --port 8080
```

On the workstation used for the Phase E verification, port 1502 belongs to a
Mock PLC process, so it was left untouched. The already-running OpenPLC runtime
was exposed through a loopback-only forwarding port, 21503, and verified with:

```powershell
$env:THINKFORGE_MODBUS_PORT = '21503'
python run_demo.py --mode openplc --ui scada --port 18082 `
  --db-path (Join-Path $env:TEMP 'thinkforge-openplc-demo.db')
```

The frozen `config/contract.json` port and register map remain unchanged. The
environment override selects the host endpoint for this run. For this specific
workstation, the temporary Docker forwarding container must still be running
to make 21503 available.

## Preserved Streamlit interface

Streamlit remains available as a separate UI choice. Use a free Modbus port if
starting a new Mock PLC:

```powershell
$env:THINKFORGE_MODBUS_PORT = '21505'
python run_demo.py --mode mock --ui streamlit --port 18501 `
  --db-path (Join-Path $env:TEMP 'thinkforge-demo-streamlit.db')
```

This legacy path uses `bridge/plc_bridge.py` to poll the historian. Do not run
that standalone poller alongside SCADA mode.

## Webots and shared historian

Set the exact same absolute database path before starting SCADA and Webots. The
SCADA `--db-path` sets the child process environment; Webots inherits the
current PowerShell environment when launched separately:

```powershell
$sharedDb = Join-Path $env:TEMP 'thinkforge-demo-mock.db'
$env:THINKFORGE_DB_PATH = $sharedDb
$env:THINKFORGE_MODBUS_PORT = '21504'
python run_demo.py --mode mock --ui scada --port 18083 --db-path $sharedDb
```

In another PowerShell window, after confirming the installed executable path:

```powershell
$env:THINKFORGE_DB_PATH = Join-Path $env:TEMP 'thinkforge-demo-mock.db'
& 'C:\Program Files\Webots\msys64\ucrt64\bin\webots.exe' `
  'visual/worlds/thinkforge_factory.wbt'
```

The executable path varies by installation. Webots reads telemetry; the SCADA
gateway writes it. An isolated path must be shared intentionally. The
controller's current startup log prints `data/thinkforge.db` literally even
when `THINKFORGE_DB_PATH` selects another database; verify its displayed count
against the selected historian and consult `docs/PHASE_E_RUNTIME_EVIDENCE.md`.

## HTTP and WebSocket inspection

The health route identifies the selected PLC backend and actual connection
port:

```powershell
Invoke-RestMethod http://127.0.0.1:18083/api/health | ConvertTo-Json -Depth 6
```

The dashboard uses the existing routes in `docs/ARCHITECTURE.md` and the
`/ws/live` frame shape documented there. Do not send PLC output writes from
browser JavaScript; issue commands only through the SCADA REST routes.

## Troubleshooting

- `Modbus port ... is already in use`: identify the listener and choose a free
  host port. Do not stop an unknown process.
- PLC offline in SCADA: check the selected mode, actual `modbus_connection`
  port, Docker runtime state and whether the expected ThinkForge project is
  loaded.
- Webots values do not follow SCADA: compare the absolute DB path used at
  process start and the newest `telemetry` row; ensure the row is fresh.
- SCADA fails to start: choose another free HTTP port. The launcher does not
  stop an existing listener.
