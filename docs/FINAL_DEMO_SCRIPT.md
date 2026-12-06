# Final Live Demonstration Runbook

This runbook uses PowerShell and the current local verification ports. Check
that each port is free before starting. Do not stop a process just because it
owns a port; identify it first. The default PLC map remains `127.0.0.1:1502`.

## 1. Environment setup and check

```powershell
cd C:\Users\singl\Downloads\Thinkforge-Digital-Twin
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python run_demo.py --mode check
```

For automated tests, install the project's test dependencies and run the final
commands from `docs/TEST_REPORT.md`.

## 2. Start Mock PLC and SCADA

In a dedicated PowerShell window:

```powershell
$sharedDb = Join-Path $env:TEMP 'thinkforge-final-demo-mock.db'
$env:THINKFORGE_DB_PATH = $sharedDb
$env:THINKFORGE_MODBUS_PORT = '21506'
python run_demo.py --mode mock --ui scada --port 18083 --db-path $sharedDb
```

Open `http://127.0.0.1:18083/`. Confirm the header shows connected and the
backend is Mock. In another PowerShell window, use the same historian path
before starting Webots:

```powershell
$env:THINKFORGE_DB_PATH = Join-Path $env:TEMP 'thinkforge-final-demo-mock.db'
& 'C:\Users\singl\AppData\Local\Programs\Webots\msys64\ucrt64\bin\webotsw.exe' `
  'C:\Users\singl\Downloads\Thinkforge-Digital-Twin\visual\worlds\thinkforge_factory.wbt'
```

If the Webots installation uses a different launcher path, use the installed
Webots GUI and open the same world file. The controller reads historian
telemetry; the three moving parts are representative animation nodes.

## 3. Normal production

In SCADA, confirm connection, set the line speed to a safe value in 100–600
mm/s, and select **Start**. Confirm the PLC reports `Conveyor_Run=true`, the
historian advances and Webots reports the same active speed and production
count. Select **Stop** and confirm the conveyor stops in SCADA and Webots.

API equivalent:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:18083/api/plc/speed `
  -ContentType 'application/json' -Body '{"speed_mm_s":240}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:18083/api/plc/start
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:18083/api/plc/stop
```

## 4. Run AI scheduling

In the dashboard, run GA or OR-Tools with **Apply to PLC** disabled first.
Review its model result. If demonstrating application, enable the explicit
apply control and confirm the PLC response and active speed. The optimizer
does not override PLC acceptance.

## 5. Demonstrate unsafe speed rejection

Use the Mock PLC only for the software demonstration:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:18083/api/plc/speed `
  -ContentType 'application/json' -Body '{"speed_mm_s":900}'
```

Expected: `rejected=true`, `accepted=false`, and the prior safe active speed
retained. It must not be clipped to 600.

## 6. Station 2 fault and recovery

Activate the Station 2 fault in the UI. The PLC must stop and latch the
conveyor. Clear the fault, keep Start low for at least one PLC scan, then
deliberately start again. Clearing a fault alone must not restart the line.

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:18083/api/plc/fault-s2 `
  -ContentType 'application/json' -Body '{"active":true}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:18083/api/plc/fault-s2 `
  -ContentType 'application/json' -Body '{"active":false}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:18083/api/plc/stop
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:18083/api/plc/start
```

## 7. E-stop

Activate E-stop, confirm Conveyor 0 and the E-stop indicator in both views,
then clear it. Confirm the line remains stopped. Hold Start low for a PLC scan
and make a deliberate restart request only after the E-stop test is complete.

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:18083/api/plc/estop `
  -ContentType 'application/json' -Body '{"active":true}'
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:18083/api/plc/estop `
  -ContentType 'application/json' -Body '{"active":false}'
```

## 8. Analytics

Review the event list, production count, trends and experiment tables. For
reproducible batch results use `docs/EXPERIMENTS.md`. Do not label deterministic
simulator outputs as plant production data.

## 9. OpenPLC demonstration

On a workstation where Docker Desktop's Linux engine is available and port
1502 is free:

```powershell
docker compose -f plc/docker-compose.yml up -d
python run_demo.py --mode openplc --ui scada --port 8080
```

For the workstation verified in Phase E, the existing runtime's loopback-only
forwarder exposes Modbus at 21503 because port 1502 is owned by the existing
Mock process. If that forwarding container is running:

```powershell
$openplcDb = Join-Path $env:TEMP 'thinkforge-final-demo-openplc.db'
$env:THINKFORGE_MODBUS_PORT = '21503'
python run_demo.py --mode openplc --ui scada --port 18082 --db-path $openplcDb
```

Confirm `backend_mode=openplc` and `plc_connected=true` before the six-step
proof. Run `experiments/run_phase_e_openplc.py` with a new evidence filename;
the runner refuses to overwrite an existing result.

## 10. Streamlit fallback

In a separate run, choose a free Modbus and UI port:

```powershell
$env:THINKFORGE_MODBUS_PORT = '21507'
python run_demo.py --mode mock --ui streamlit --port 18501 `
  --db-path (Join-Path $env:TEMP 'thinkforge-final-demo-streamlit.db')
```

## 11. Safe shutdown

Stop the line and leave Start low. Press `Ctrl+C` in each `run_demo.py` window;
the launcher stops only the child processes it started. Do not stop the
pre-existing port-1502 process or remove the OpenPLC volume as part of a demo
shutdown. Webots can be stopped through its normal UI when the demonstration is
complete.
