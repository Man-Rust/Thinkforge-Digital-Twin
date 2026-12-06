# Phase E Runtime Evidence

## OpenPLC: actual software runtime

Docker Desktop's Linux engine is available (`Docker Desktop`, server version
29.10.1). Container `thinkforge-openplc-runtime` ran image
`ghcr.io/autonomy-logic/openplc-runtime:latest`, reported healthy, and exposed
OpenPLC Runtime v4.4.0 inside Docker. Its persistent project snapshot is named
`ThinkForge_PLC`; the loaded program is a `main` ST POU.

The runtime log reported 11 segmented `%QX` coil bits and `%MW` holding
registers 1024–1026, consistent with `config/contract.json`. The archived
runtime POU includes the same coil/register assignments and safety sequence
as `plc/main_plc.st`; it has formatting differences and an extra unused
`Previous_Part_Exit0` variable. No PLC source, frozen map or Compose file was
changed during verification.

Host port 1502 was occupied by an existing project Mock PLC process (PID
42848); it was identified and left running. Docker's existing OpenPLC container
had no host port bindings. Rather than recreate it or alter Docker settings, a
temporary loopback-only forwarding container exposed the runtime at
`127.0.0.1:21503`. The frozen default contract remains 1502; `THINKFORGE_MODBUS_PORT`
selected 21503 for these runs. SCADA health reported:

- `backend_mode: openplc`
- `plc_connected: true`
- actual connection `127.0.0.1:21503`
- poller, live cell and pulse worker alive

The six-step sequence passed against the actual runtime: Start; accept 250
mm/s; reject 900 mm/s and retain 250; S2 fault stops the conveyor; clear fault,
hold Start low, deliberately recover; E-stop stops the conveyor and clearing it
does not restart. Final telemetry was Start 0, Conveyor 0, Active Speed 250,
E-stop 0 and S2 fault 0. The proof was run once directly and repeated after the
Modbus connection-reuse fix via the application launcher. Evidence is in
`exp06_openplc_safety.csv/.json` and
`exp06_openplc_safety_post_socket_reuse.csv/.json`.

## Mock PLC evidence (kept separate)

The Mock PLC safety proof also passed 6/6. Its manifest explicitly says
`backend_mode=mock` and `openplc_verified=false`. The user's reported Webots
movement at 240 mm/s with output 21 is recorded as Mock integration evidence
only. It is not OpenPLC evidence.

The earlier screenshot `webots_live.png` is another Mock sample. During this
turn, a Webots screenshot captured `SPEED: 240 mm/s` and `OUTPUT: 87` while the
parts visibly moved. The selected isolated Mock historian contained
`production_count=87` at the matching observation. A stopped-state capture
showed the 240 mm/s setting and output 135; after stopping, the historian had
`System_Start=0` and `Conveyor_Run=0`. These counts differ because production
continued between observations.

New Webots evidence images:

- `experiments/results/phase_e_20261206/webots_mock_shared_running_20261206.png` — running, 240 mm/s, output 87.
- `experiments/results/phase_e_20261206/thinkforge_factory.png` — earlier stopped-state capture.

The S2 fault and E-stop inputs were also exercised through Mock SCADA; historian
rows confirmed each input active with Conveyor 0, then confirmed each cleared
with Start and Conveyor still 0. The PLC keeps the authoritative interlock.
Webots is read-only and mirrors those fields from telemetry.

## Shared SCADA/Webots historian

The running Mock stack at `http://127.0.0.1:18080` reported backend `mock`, a
connected PLC at 21502 and used
`%TEMP%\thinkforge_phase_e_shared_20261206.db`. The latest observation matched
the Webots label at 240 mm/s and output 87. In contrast, the repository-default
`data/thinkforge.db` then showed speed 350 and count 500. This confirms that the
visible Webots sample followed the isolated Mock historian used for the live
demo rather than the repository-default sample.

The controller calls `get_latest_telemetry()` and `data/db.py` resolves
`THINKFORGE_DB_PATH` at import time. Its startup console message currently
prints `data/thinkforge.db` literally even when the environment override points
elsewhere. That message is misleading; it was not treated as evidence of the
actual read path. No protected Webots source was edited.

Webots animates three representative part nodes. It does not mirror individual
`LiveCellSimulator` coordinates, queue membership or each part's station
progress because the current shared historian stores PLC snapshots and
completions rather than live part positions.

## Other observed process state

At initial inspection, the pre-existing Mock PLC was listening on 1502 (PID
42848); the pre-existing SCADA servers were on 8080 and 18080; Mock PLC on
21502; Webots was already open. They were not terminated. The 8080 SCADA
instance reported its PLC disconnected during this turn; the isolated 18080
Mock stack was connected and used for Webots checks. Fresh launcher checks used
18083 (Mock SCADA), 18082 (OpenPLC SCADA) and 18501 (Streamlit).

The temporary forwarding container was created only to reach the existing
OpenPLC container on loopback port 21503; Docker configuration and its
persistent OpenPLC volume were not changed. Temporary historian databases were
placed under `%TEMP%`, not in the repository.
