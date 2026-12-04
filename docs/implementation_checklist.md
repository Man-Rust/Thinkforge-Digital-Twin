# ThinkForge Implementation Checklist

This checklist records work verified in the current checkout. The referenced
repository audit and implementation plan were not present in this checkout or
in the supplied ChatGPT conversation, so priorities below are based on the
checked-in integration contract and directly observed implementation gaps.

## Priority 1 — Preserve and align existing PLC integration

- [x] Keep the frozen Modbus addresses and default endpoint in
  `config/contract.json` unchanged.
- [x] Make Mock PLC fault recovery match OpenPLC: clear the fault, take
  `System_Start` low to reset the safety latch, then deliberately start again.
- [x] Keep integration tests isolated from an already-running service on port
  1502 by allowing a temporary test port; normal demos still use the contract
  endpoint.
- [x] Allow the complete mock stack to use an alternate Modbus port and report
  the actual selected port when it starts.
- [x] Add README instructions for the local mock stack and alternate ports.
- [x] Update the contract's recovery wording to describe the actual reset
  sequence.
- [x] Correct README wording to describe strict speed rejection, not clamping.
- [x] Replace deprecated Streamlit width arguments and set the minimum version
  to `1.51.0`, which supports the current width API.
- [x] Tell HMI operators to stop and deliberately restart after clearing a
  Station 2 fault.
- [x] Check: `test_mock_plc_safety_and_rising_edge_counting` passes.

## Priority 2 — Preserve concurrent historian use

- [x] Close SQLite connections after each historian operation so WAL files are
  not left locked, especially on Windows.
- [x] Check: `test_sqlite_wal_historian` passes and cleans up its temporary DB.

## Priority 3 — Complete repository-wide verification

- [x] Install declared dependencies in the ignored `.venv` and run the suites:
  7 core/integration tests and 7 PLC safety tests pass.
- [x] Run `.venv/Scripts/python.exe run_demo.py --mode check`; config, twin,
  DEAP, OR-Tools, bridge/HMI/PLC file checks pass.
- [x] Run the complete mock stack on isolated ports `56989` (Modbus) and
  `56990` (HMI); the HMI health endpoint returned HTTP 200 and the mock PLC
  returned its default stopped state. The stack remains available at
  `http://127.0.0.1:56990`.
- [x] Read the live endpoint with `python -m bridge.plc_bridge --once`; the
  published coils and holding registers responded.
- [ ] Reconcile the live PLC state before further runtime testing. An early
  integration-test run used the fixed contract port before temporary-port
  isolation was added. The later read-only snapshot showed
  `System_Start=TRUE`, `Conveyor_Run=TRUE`, active speed `220 mm/s`, proposed
  speed `900 mm/s`, rejection `TRUE`, and production count `11`; the original
  state is unknown. No writes were sent after that snapshot.
- [ ] Verify the OpenPLC runtime mapping and safety recovery against a running
  OpenPLC instance after the live state is reconciled.
- [ ] Verify the Webots controller in Webots; the simulator is not verified in
  this session.

## Existing functionality retained

- PLC Structured Text, Modbus bridge, historian schema, dashboard, simulator,
  optimizers, and Webots assets remain present.
