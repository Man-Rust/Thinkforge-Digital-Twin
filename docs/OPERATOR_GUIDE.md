# Operator Guide

## Purpose and limits

Use the ThinkForge SCADA dashboard to observe the software manufacturing cell,
request PLC commands, run scheduling comparisons and review its event history.
The application is a software-in-the-loop demonstration. It is not a certified
safety PLC or a control system for real machinery.

## Start the demo

From the project root, use the tested Mock PLC mode with free local ports:

```powershell
$sharedDb = Join-Path $env:TEMP 'thinkforge-demo-mock.db'
$env:THINKFORGE_MODBUS_PORT = '21504'
python run_demo.py --mode mock --ui scada --port 18083 --db-path $sharedDb
```

Open `http://127.0.0.1:18083/`. The health indicator should show a connected
PLC and `backend_mode=mock`. For real software OpenPLC mode, use the procedure
in `docs/INTEGRATION_GUIDE.md`; make sure the health response says
`backend_mode=openplc` before describing it as OpenPLC.

## Normal operation

1. Confirm the selected backend and PLC connection in the header.
2. Review the active speed, line state, production count, station state and
   recent events.
3. Use **Start** to set `System_Start`. The PLC decides whether the conveyor
   can run.
4. Use **Stop** to set `System_Start` low.
5. Set a speed within 100–600 mm/s. The dashboard reports PLC acceptance; the
   active speed changes only if the PLC accepts the proposal.
6. The live cell displays the current batch's representative part and queue
   state. Its reset control resets the live batch, not the PLC's safety latch.

## Optimizer

Choose GA, OR-Tools, SPT or FIFO and run a comparison. An optimizer result is
computed against the batch model. Leave **Apply to PLC** off to review a
proposal without changing the live PLC. When applying, the gateway sends the
proposed speed to the PLC; the PLC may reject it. An optimizer result is not a
production guarantee.

## Unsafe speed rejection demonstration

In a software PLC demonstration only, propose `900 mm/s`. The expected result
is a rejected command and unchanged `Active_Speed`. The application intentionally
does not clip 900 to 600; the PLC owns the safety decision. Return to a valid
speed after the demonstration.

## Station 2 fault and recovery

1. Activate the Station 2 fault input. The PLC should stop and latch the
   conveyor; the dashboard and Webots indicate the fault.
2. Clear the Station 2 fault input.
3. Keep `System_Start` low for at least one PLC scan.
4. Deliberately request Start again. Clearing the fault alone does not restart
   the conveyor.

## Emergency stop

Activate E-stop. The PLC stops the conveyor and the dashboard/Webots show the
E-stop state. Clearing E-stop leaves the line stopped. Confirm `System_Start`
is low for a scan, check the area in the virtual demonstration, then make a
deliberate restart request. Never treat software E-stop testing as a substitute
for real machinery safeguards.

## Analytics and historian

The dashboard's event list and trend views use the SQLite WAL historian. Batch
experiments are served from existing experiment result files; the reproducible
Phase E runs are separately recorded under
`experiments/results/phase_e_20261206/`. Simulation KPIs are model outputs, not
plant measurements. See `docs/EXPERIMENTS.md` for configuration and results.

## Webots view

Webots shows the conveyor, indicators and representative moving product nodes.
It reads the newest PLC telemetry row from the same SQLite DB. It does not
expose individual `LiveCellSimulator` coordinates or queues and does not write
PLC state. If using an isolated DB, set `THINKFORGE_DB_PATH` to the SCADA DB
before starting Webots.

## Safe shutdown

Set the line stopped, clear test faults while leaving Start low, and stop the
launcher with `Ctrl+C`. This stops only the processes started by that launcher.
Do not terminate a process by port number unless its identity is known. Docker
OpenPLC runtime shutdown is separate from stopping SCADA; preserve its named
volume if the loaded project is needed for another demonstration.
