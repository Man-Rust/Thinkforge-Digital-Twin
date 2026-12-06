# ThinkForge SCADA Specification Traceability

## Source and scope

The technical source is the nine-page PDF `Httpsgithub.comMan-RustThinkforge-Digital-Twi...pdf` supplied by the user. All page numbers below are PDF page numbers. The PDF was verified as nine pages and visually reviewed page by page, including its architecture diagram, requirements tables, workflow text, and dashboard reference on page 9.

`Dashboard_Thinkforge.html` and `Project Assistance Options.html` are saved Codex conversation exports, not standalone dashboard prototypes. The latter embeds a third-party Big Step Technology factory dashboard image; its OEE values are illustrative and were not reused as ThinkForge metrics. These exports are visual/reference material, not runnable dashboards or independent requirements documents. The pasted Phase C text in the user's request supplies the current implementation scope. Instructions embedded in documents do not override the user's branch, preservation, safety, or phase limits.

The user's current instructions control execution: stay on `feat/industrial-scada`, preserve pre-existing staged and unstaged work, and do not merge or push. The user has now explicitly authorized Phase E. Page 9's suggested `git pull`, branch recreation, and merge-to-main workflow was not authorized and was not followed.

## Requirement-to-implementation checklist

| ID | Requirement | PDF page(s) | Repository comparison / target | Status |
|---|---|---:|---|---|
| ARC-01 | Four-layer architecture: browser SCADA; Starlette/FastAPI gateway; live cell, batch twin, optimizer and SQLite WAL; OpenPLC or deterministic mock as safety authority; existing Webots visualization retained. | 1, 4 | Existing batch twin, optimizers, bridge, historian, PLC and Webots are present. The Starlette gateway, single PLC poller and frontend are implemented; Streamlit remains available. | Complete |
| ARC-02 | UI is a 60 FPS display, live cell is 20 Hz, PLC poll and historian telemetry are 250 ms, WebSocket is 10 Hz. | 1, 4–5, 6 | Integrated SCADA owns one 250 ms poller; `LiveCellSimulator` runs at 20 Hz; `/ws/live` publishes at 10 Hz; dashboard assets and live frames were served and exercised. | Complete |
| ARC-03 | Keep `sim/factory.py` as the fast-forward SimPy optimizer engine; the live cell is a separate deterministic engine based on its constants. | 2–4 | Existing batch API and KPI keys are established and protected. | Complete |
| CELL-01 | Add `sim/live_cell.py`: deterministic, real-time 20 Hz manufacturing cell, with a default time scale of 10 and selectable scales 1, 5, 10, 20. | 1–4 | Implemented as a manually step-able deterministic engine plus optional 20 Hz runner; wall-clock ticks advance simulation time by the selected scale. | Complete |
| CELL-02 | Read PLC state (`conveyor_run`, `active_speed_mm_s`, `e_stop`, `fault_s2`); conveyor speed is converted from mm/s to m/s. | 1, 3–4 | Bridge exposes the state through `PLCBridge.read_all_state()`; the new engine accepts snapshots and does not own Modbus I/O. | Complete |
| CELL-03 | Model one linear product path: infeed → S1 prep → 2.0 m belt → S2 bottleneck → 2.0 m belt → S3 inspect → outfeed. | 1, 3–4, 9 | Batch constants define 2.0 m between stations. Page 1 explicitly overrides the crossed conveyor artwork in the page 9 reference with a strictly linear layout. | Complete |
| CELL-04 | Spawn products from a replaceable order, defaulting to `load_order()` (500 parts), and track each part's `part_id`, `part_type`, `stage`, `x_m`, and normalized `progress`. Required stages: `belt_in`, `q1`, `s1`, `belt_12`, `q2`, `s2`, `belt_23`, `q3`, `s3`, `belt_out`, `done`. | 3–4 | Default order is `data/order_500.csv`; live per-part state is internal to the new engine. | Complete |
| CELL-05 | Use existing S1/S2/S3 processing times and station power constants; model station queues and rolling utilization; make 4.0 s S2 type-change setup explicit and expose its active/remaining state. | 3–4 | Uses constants in `sim/factory.py`; live queues/positions and 4 s setup are tested. | Complete |
| CELL-06 | On stop, E-stop, or S2 fault, freeze all part positions and processing/changeover timers in place. When powered but halted, idle power still accumulates. | 3–4 | Live cell fails closed from PLC snapshots; freeze and powered-idle energy are tested. | Complete |
| CELL-07 | Expose instantaneous `live_power_kw`, cumulative `energy_kwh`, `energy_per_part_wh`, `live_throughput_pph`, `changeovers`, and `sim_elapsed_s`. Conveyor draw follows `0.25 + 4.5 * v**2`; use existing station active/idle kW values. | 3–4 | Uses batch constants and exposes live metrics; no values are fabricated. | Complete |
| CELL-08 | On S3/outfeed completion invoke a production callback that requests a clean rising edge on PLC coil 10 (`Part_Exit_Pulse`); the eventual SCADA implementation must use a non-blocking pulse queue so Modbus I/O never stalls the 20 Hz loop. | 4 | LiveCell callback feeds a deduplicating queue; one worker calls `PLCBridge.pulse_part_exit()` under the shared lock. | Complete |
| CELL-09 | Support loading an optimizer-provided part sequence and resetting to FIFO or another named strategy (`reset_order(sequence=None, strategy="FIFO")`). | 4 | Optimizer results and cell-control requests can replace/reset the live order. | Complete |
| API-01 | Add `scada/server.py`, served by Uvicorn at `127.0.0.1:8080`; manage graceful startup/shutdown, PLC polling, LiveCellSimulator and thread-safe shared Modbus access. | 1, 4–5, 7 | Uses one `PLCBridge` under a shared `RLock`; the server owns one poller, cell runner and pulse worker. Uvicorn CLI defaults to `127.0.0.1:8080`. | Complete |
| API-02 | One 250 ms PLC poller updates an in-memory snapshot and writes telemetry/transitions through `data/db.py`; on disconnect, log `plc_connected=False` and reconnect without crashing. | 4 | Existing schema is used unchanged. Disconnect state is marked unavailable/stale and the cell fails closed; polling retries. | Complete |
| API-03 | One background live-cell loop uses the most recent PLC snapshot; keep polling, optimizer work and Modbus operations from blocking ASGI/WebSocket service. | 4–5 | The 20 Hz cell and pulse work use dedicated threads; optimizer and Modbus HTTP operations use `anyio.to_thread.run_sync`; WebSocket snapshot/historian reads are offloaded. | Complete |
| WS-01 | WebSocket `GET /ws/live`, target 10 Hz. Each JSON frame has top-level `plc`, `cell`, `history`, `events`. `plc` carries all coils/registers, connection state and backend mode; `cell` carries active part coordinates, station state/progress/utilization, queue depths, S2 changeover flag, live kW/throughput/energy, `time_scale` and active strategy; `history` is the last 120 telemetry points; `events` is the latest 30 SQLite WAL events. | 4–5 | Implemented from synchronized PLC snapshot, live cell snapshot and existing historian accessors. | Complete |
| API-04 | `GET /api/health`: system health, contract metadata and PLC connection. | 5 | Returns service health, frozen contract metadata, actual configured connection and background worker status. | Complete |
| API-05 | `POST /api/plc/start`: write only `System_Start=True`; reject with a clear JSON error while E-stop or S2 fault is active. `POST /api/plc/stop`: write `System_Start=False`. | 5 | Start check and write are atomic under the shared Modbus lock; stop writes only the agreed command input. | Complete |
| API-06 | `POST /api/plc/estop`, body `{"active": bool}`: active sets `E_Stop=True` and `System_Start=False`; inactive clears `E_Stop=False`. `POST /api/plc/fault-s2`, body `{"active": bool}`: write `Fault_S2`. | 5 | Clears do not automatically restart; PLC latch reset remains required. | Complete |
| API-07 | `POST /api/plc/speed`, body `{"speed_mm_s": int}`: write register 1024 before coil 2; return PLC acceptance/rejection and preserved active speed. Accept any Modbus 16-bit value, including 900, so PLC performs rejection. | 5 | Uses `PLCBridge.propose_ai_speed()` under the shared lock; tests verify 900 reaches Mock PLC and previous speed remains active. | Complete |
| API-08 | `POST /api/cell/control`: set `time_scale` to 1/5/10/20, toggle stochastic `noise`, or reset the batch. | 5 | Supports `time_scale`, `noise`, and `reset_batch` body fields; optional sequence/strategy are passed to the live cell. | Complete |
| API-09 | `POST /api/optimizer/run`, body includes `method` (`ga`, `ortools`, `spt`, `fifo`), `fault_s2`, `apply_to_plc`: run off the event loop, log through `optimizer_runs`, apply proposed speed and optionally optimized order. | 5 | FIFO/SPT use the existing baseline routines; GA/OR-Tools use the existing optimizer API. Work and historian writes run in a worker thread; speed is applied only when requested. | Complete |
| API-10 | `POST /api/exp4/run`: execute the six-step closed-loop safety sequence against connected PLC and expose its progress live. | 5 | Runs as a background task, logs each step into SQLite events, and follows the Start-low PLC reset after faults. | Complete |
| API-11 | `GET /api/experiments`: serve parsed CSV data for experiments 1–5; static `/results/*` serves existing PNG plots. | 5 | Reads only the existing CSV/PNG files; plot route allows only existing `plot_*.png` basenames. | Complete |
| UI-01 | Pure HTML5, CSS and ES modules with Canvas/SVG, served directly by Python; no Node.js/npm build. | 2, 5–6 | `scada/static/` contains the HTML, CSS and browser ES modules. Starlette serves `/` and mounts `/static`; no build tooling or new frontend dependency is used. | Complete C |
| UI-02 | ISA-101 charcoal control-room theme: `#0d1117` background, `#151b23` cards, `#1c2430` elevated surfaces, `#2a3545` borders, `#e6edf3` primary text, `#8b949e` muted text; tabular telemetry and restrained decoration. | 2, 6 | `scada/static/styles.css` uses the required tokens, tabular numerals, low-motion transitions, and a compact 16:9 dashboard layout. | Complete C |
| UI-03 | Status colors: emerald nominal/running, cyan active speed/Type A, amber warning/changeover/Type B, crimson fault/E-stop/rejection, emerald-green Type C. | 6 | Palette is defined in CSS and Canvas; PLC rejection, fault, disconnected/stale, and running states use text as well as color. | Complete C |
| UI-04 | Sticky THINKFORGE // DIGITAL TWIN SCADA header, LIVE SCADA / AI & BENCHMARKS / TWIN VALIDATION views, PLC state, conveyor state, active speed, count, available power, prominent E-stop and manual reset. | 6 | Top status rail is bound to PLC registers/coils and `cell.live_power_kw`. Reset sends only the backend clear command and does not restart the line. | Complete C |
| UI-05 | Widescreen linear infeed → S1 → 2.0 m belt → S2 → 2.0 m belt → S3 → outfeed; actual parts/positions, utilization/progress/queues, changeover and fault state; 60 FPS Canvas interpolation between backend snapshots; 1/5/10/20x, noise and batch controls. | 6–7 | `factory_canvas.js` renders only `/ws/live` cell snapshots and interpolates observed part positions; movement freezes on halt, fault, E-stop, disconnection, or stale telemetry. The 1280×720 browser check showed the live dashboard, controls, chart and event log together. | Complete C |
| UI-06 | PLC safety card with actual 100–600 mm/s operating range, active-speed gauge, Start/Stop/Fault S2/E-stop/reset, speed proposal, unsafe 900 test, Exp 4 runner, persistent interlock banners; FIFO/SPT/OR-Tools/DEAP GA optimizer with fault option and actual KPIs. | 6–7 | Controls call the existing REST routes. The active gauge reads `plc.holding_registers.Active_Speed`; 900 is sent to the PLC. Apply uses the existing optimizer route with `apply_to_plc=true`, which recomputes before application. | Complete C |
| UI-07 | Proposed/active speed history, production count and safe band; SQLite event table; AI & Benchmarks and Twin Validation views with experiment data and plots. | 7 | Chart and event rows consume `history` and `events`; views consume `/api/experiments` and existing `/results/plot_*.png`. Current optimizer KPIs render from the actual run response. The backend has no optimizer-history REST route, so historical optimizer rows are not exposed or fabricated by this UI. | Complete C with noted API gap |
| UI-08 | WebSocket at 10 Hz with PLC/cell/history/events data, exponential reconnect, stale detection, graceful missing values, no fabricated state, and no full-page reload polling. | 4–5 | `/ws/live` top-level schema is unchanged. The UI consumes actual PLC coils/registers, cell snapshots, historian rows and events; a browser test observed stale/frozen state during outage and live status after reconnect. | Complete C |
| UI-09 | Command feedback, loading and duplicate protection; PLC remains final safety authority; E-stop is immediate; no automatic restart after reset. | 5–7 | Commands are serialized per action in the UI, show gateway/PLC results, and preserve PLC rejection semantics. No PLC-owned output is written from JavaScript. E-stop and clear/restart behavior were exercised against Mock PLC. | Complete C |
| ORCH-01 | Extend `run_demo.py` with `--mode mock|openplc|check`, `--ui scada|streamlit`, default SCADA, and `--port 8080`; mock starts `bridge/mock_plc.py` then only `scada/server.py` (no separate poller), OpenPLC connects at 127.0.0.1:1502, Streamlit stays usable. | 7–8 | Launcher defaults the UI to SCADA on port 8080; starts the existing mock only in mock mode; SCADA owns its single poller; OpenPLC mode uses the contract endpoint and stays available offline; Streamlit keeps its existing historian bridge. Optional `--db-path` isolates both UI modes. | Complete D |
| ORCH-02 | Add `tests/test_scada.py`: LiveCell unit tests for linear advancement, full freeze, 4 s S2 changeover and callback; Starlette TestClient integration against mock PLC for health/start/speed acceptance/unsafe 900 rejection/safe speed retention/fault/E-stop/optimizer/WebSocket shape. | 7–8 | Five Phase A tests are retained; backend tests exercise all four optimizer modes, pulse deduplication, disconnects, concurrency, control endpoints and shutdown. | Phase A/B tests complete |
| ORCH-03 | README quick-start commands for mock/OpenPLC and updated architecture, without altering existing integrations. | 8 | README now documents SCADA-first startup, OpenPLC mode and the preserved Streamlit fallback. Detailed setup and limits are in `docs/INTEGRATION_GUIDE.md`. | Complete E |
| VER-01 | Verify syntax/compilation, all original and new tests, `run_demo.py --mode check`, HTTP 200 health/experiments and WebSocket JSON; no database/WAL/SHM/cache/temp artifacts tracked. | 8 | Final Phase E check: 25 PASS / 0 FAIL / 2 SKIP; all 35 unit/integration tests passed; `py_compile` passed for 30 project Python files. Mock SCADA and Streamlit launcher paths returned HTTP 200; OpenPLC mode reported `backend_mode=openplc`, connected, and passed the six-step runtime proof. Webots showed Mock-backed motion, stop, speed and output; see runtime evidence for historian-path limitation. | Complete E |
| DATA-01 | PDF page 2 and page 9 display example improvements/KPIs; they are demonstration examples, not measured outcomes from this implementation. Use real simulation/optimizer output and clearly label illustrative values. | 2, 9 | Existing experiment CSV/plots are present. Do not rewrite or claim their results without re-running the corresponding experiment. | Applies throughout |

## User-requested deliverables beyond the PDF

These come from the user's kickoff instructions, not from a PDF page requirement: final architecture documentation, operator guide/runbook, experiment results, automated test report, viva Q&A, and a professional 10–12 slide presentation or reproducible generation script.

## Phase E completion checklist

| Deliverable | Source requirement | Result |
|---|---|---|
| Preserve prior results and write a non-overwriting experiment runner | User's Phase E brief; PDF pages 2 and 9 distinguish example KPIs from measured runs | `experiments/run_phase_e.py` refuses an existing output directory. The five deterministic simulation experiments are stored once under `experiments/results/phase_e_20261206/`. |
| PLC safety proof, including 900 mm/s rejection and E-stop | User's Phase E brief; PDF pages 4–5 safety/PLC contract | Mock proof and actual OpenPLC proof are separate artifacts. Both OpenPLC executions report 6/6; results explicitly name `backend_mode=openplc`. |
| OpenPLC/runtime and mapping compatibility | User's Phase E brief; PDF pages 4–5 | Docker Linux engine and OpenPLC v4.4.0 verified. Modbus contract stayed unchanged; host port 21503 was used through a loopback-only forwarder because port 1502 remains owned by the existing Mock process. |
| Webots and shared historian | User's Phase E brief; PDF pages 1 and 4 | Webots was observed at 240 mm/s with Mock-backed output 87, matching the isolated Mock historian; user-provided output 21 at 240 mm/s is preserved as separate Mock evidence. The controller's startup log still prints the default DB path literally. |
| Regression, launcher modes and Python compilation | User's Phase E brief; PDF page 8 | 25 PASS / 0 FAIL / 2 SKIP from `--mode check`; 35 tests passed; 30 Python files compiled; Mock SCADA, OpenPLC and Streamlit launcher modes were exercised. |
| Final documentation and presentation | User's Phase E brief; PDF pages 8–9 | See `docs/ARCHITECTURE.md`, `INTEGRATION_GUIDE.md`, `OPERATOR_GUIDE.md`, `EXPERIMENTS.md`, `TEST_REPORT.md`, `FINAL_DEMO_SCRIPT.md`, `FINAL_VIVA_QUESTIONS.md`, and the presentation artifact. |

## Phase A implementation checklist

- [x] Implement `sim/live_cell.py` without editing the batch simulator, optimizer API, PLC, Webots, frozen contract, shared order CSV, or existing tests.
- [x] Add isolated live-cell unit tests in `tests/test_scada.py` covering flow, halted freeze, S2 changeover, time scaling, rolling utilization, metrics and completion callback.
- [x] Run the new unit tests; inspect only Phase A changes and verify prior staged/unstaged files remain as they were.

Phase A verification: `.venv/Scripts/python.exe -m unittest discover -s tests -v`
passed all 12 tests (the original seven plus the five new live-cell tests).
`py_compile` passed for `sim/live_cell.py` and `tests/test_scada.py`; `git diff
--check` reported no whitespace errors. The original staged Webots paths and
unstaged checklist change remain present and untouched.

## Phase B implementation checklist

- [x] Add the Starlette/Uvicorn gateway with one synchronized PLC controller,
  one 250 ms poller, the live cell runner and one completion pulse worker.
- [x] Implement safety-aware REST routes, background optimizer and Experiment 4
  tasks, experiments CSV responses, safe plot serving, and the 10 Hz WebSocket.
- [x] Extend `tests/test_scada.py` without changing its five Phase A tests.
- [x] Verify compilation, all original and new tests, and actual Uvicorn HTTP /
  WebSocket connectivity against the Mock PLC.

Phase B verification: `.venv/Scripts/python.exe -m unittest discover -s tests
-v` passed all 23 tests (the original seven, five Phase A tests, and eleven
backend integration tests). `python -m py_compile scada/server.py
sim/live_cell.py tests/test_scada.py` passed. An actual Uvicorn process against
the Mock PLC returned HTTP 200 for `/`, `/api/health`, `/api/experiments`, and
delivered a valid `/ws/live` JSON frame. Tests used temporary SQLite databases.

## Phase C implementation checklist

- [x] Add the no-build ISA-101 HTML/CSS/ES-module frontend in `scada/static/`.
- [x] Serve the frontend at `/` and assets at `/static/*`. This corrects the
  Phase B root JSON placeholder, which otherwise prevented the requested UI
  from being served. PLC polling, safety logic, REST schemas and WebSocket
  schema were not changed.
- [x] Bind PLC controls, speed proposals, cell controls, optimizer, Experiment 4,
  historian, experiment tables and existing plot files to their implemented
  routes and actual response fields.
- [x] Add static delivery assertions to the existing SCADA route test; keep all
  Phase A/B assertions and all seven original tests.
- [x] Verify a 1280×720 browser view, live cell motion, START/STOP, valid and
  unsafe speed handling, S2 fault/clear, E-stop reset without restart, optimizer
  result/apply, Experiment 4's six event-backed proof steps, cell controls,
  tables/plots, stale telemetry freeze and WebSocket reconnection.
- [x] Rerun all tests and inspect the final diff before stopping at Phase C.

Phase C verification: `.venv/Scripts/python.exe -m unittest discover -s tests
-v` passed all 23 tests. `py_compile` passed for the backend and SCADA tests;
`git diff --check` passed. Browser checks used a temporary Mock PLC listener,
an isolated SQLite database under the operating-system temp directory, and a
1280×720 viewport. Browser console error/warning output was empty. The root
page, stylesheet, JavaScript modules, plots, WebSocket updates and the controls
listed above were exercised. No OpenPLC test or Phase D orchestrator change was
made.

### Phase C API limits

- The existing optimizer endpoint accepts `apply_to_plc`; it does not accept a
  saved optimizer result. The Apply action therefore reruns the selected
  method with PLC application enabled and renders that second actual response.
- The SQLite `optimizer_runs` table exists, but no HTTP endpoint exposes its
  rows. The dashboard displays the current optimizer result and existing
  experiment tables/plots; it does not invent an optimizer-history route.

## Phase D integration checklist

- [x] Extend `run_demo.py` with SCADA and Streamlit selection, mock/OpenPLC
  operation modes, configurable HTTP port, and optional isolated database path.
- [x] Keep the SCADA gateway as the only polling owner in SCADA mode. Preserve
  the existing historian bridge when running the legacy Streamlit dashboard.
- [x] Add child startup checks, owned-child shutdown, port collision handling,
  offline PLC messaging, and reconnect-safe SCADA supervision.
- [x] Verify root asset aliases (`/styles.css`, `/app.js`,
  `/factory_canvas.js`) while retaining the Phase C `/static/*` paths. Check
  health/experiments routes, MIME types, and browser module imports over HTTP.
- [x] Expand check mode to report Python/dependency/import/repository/contract,
  isolated database, real Mock PLC readiness, PLC folder, and Webots folder
  checks as PASS/FAIL/SKIP. The check mode does not claim OpenPLC or Webots
  runtime verification.
- [x] Add launcher unit tests for CLI parsing, mode setup, Streamlit fallback,
  ports, check dispatch, child cleanup, PLC reconnection supervision, and
  startup failure.
- [x] Run all tests and syntax checks; exercise the actual Mock PLC SCADA and
  Streamlit applications using temporary SQLite databases; inspect a
  1920×1080 browser view served from `http://127.0.0.1:8080/`.

Phase D verification: the full unittest suite passed all 35 tests, including
the original 23. `py_compile` passed for the launcher, SCADA server, live cell,
database module, and test modules; `git diff --check` passed. `python run_demo.py
--mode check` reported 25 PASS, 0 FAIL, and 2 SKIP (OpenPLC and Webots external
runtime checks). The live SCADA launcher verified HTTP delivery and module
imports; browser checks observed a live WebSocket, moving products, successful
start and safe optimizer apply, rejected 900 mm/s proposal, SQLite event and
telemetry updates, an offline interval, and reconnection. The Streamlit
fallback rendered its existing dashboard over HTTP. Both live launch sessions
were stopped and their HTTP/Modbus ports released. Live databases were created
under the operating-system temporary directory; the project's default SQLite
database was not used.

### Phase A design details where the PDF leaves parameters open

- Live station utilization uses a 60 simulated-second rolling window; the PDF
  requires a rolling value but does not specify the window duration. The
  snapshot also exposes cumulative station busy seconds for auditability.
- Part release pacing follows the existing batch simulator's default
  speed-coupled interval (`1.5 / speed_m_s`) because the live-cell prompt
  specifies an active order but not a separate release cadence.
- Infeed and outfeed are represented as 2.0 m segments so the full linear part
  path has concrete positions; the two inter-station transfer segments use
  the frozen `STATION_DISTANCE_M` value directly.
