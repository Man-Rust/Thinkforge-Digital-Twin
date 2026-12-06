# Phase E Test Report

**Workspace:** `Thinkforge-Digital-Twin`  
**Branch:** `feat/industrial-scada`  
**Test environment:** Python 3.11.9, Windows, repository `.venv`

## Automated checks

| Check | Result | Evidence |
|---|---|---|
| `python run_demo.py --mode check` | **25 PASS, 0 FAIL, 2 SKIP** | Contract, dependencies, required files, imports, seeded model/optimizer smoke checks, isolated SQLite and local PLC/world folder checks passed. The two skips are check-mode's external OpenPLC and Webots runtime checks; separate runtime tests are recorded below. |
| `python -m unittest discover -s tests -v` | **35 tests passed** | Exit code 0; all original and Phase A–D tests remain included. |
| `py_compile` | **30 project Python files passed** | Compiled to a temporary directory, leaving no `.pyc` files in the repository. |
| Mock SCADA launcher | **Passed** | `run_demo.py --mode mock --ui scada --port 18083`, `backend_mode=mock`, PLC connected, expected dashboard/API/assets returned HTTP 200. |
| Streamlit fallback | **Passed** | `run_demo.py --mode mock --ui streamlit --port 18501`; dashboard root returned HTTP 200 and the bridge kept one established Modbus session. |
| OpenPLC SCADA launcher | **Passed** | `run_demo.py --mode openplc --ui scada --port 18082`; health reported connected `backend_mode=openplc` on the isolated host endpoint 21503. |
| OpenPLC six-step safety proof | **Passed, 6/6** | Actual software OpenPLC runtime; evidence in the two OpenPLC CSV/JSON files under `experiments/results/phase_e_20261206/`. |
| Mock six-step safety proof | **Passed, 6/6** | `backend_mode=mock`; separate CSV/JSON files. This is not OpenPLC evidence. |
| Webots shared-historian integration | **Passed for Mock-backed display path** | Observed moving/stopped states and speed/count values; checked the visible count against the isolated Mock historian. User-provided 240 mm/s / output 21 is recorded as Mock-only. |

## Regression fix

The first Phase E Mock launcher attempt failed with Windows `WinError 10048`.
Inspection found approximately 13,700 localhost TCP connections in
`TIME_WAIT`. `PLCBridge` had been opening and closing one TCP connection for
each individual register/coil request. It now keeps the Modbus TCP connection
open across requests (`auto_close=False`), matching the library's default.
No contract address, command order or safety rule changed. After the change,
Mock SCADA, Streamlit and OpenPLC launch modes all connected through a single
established Modbus session, the full 35-test suite passed, and the actual
OpenPLC six-step safety proof passed again.

## Skips and limits

`--mode check` always skips the external OpenPLC and Webots runtime checks; that
does not mean either runtime failed. OpenPLC and Webots were separately tested
in Phase E. Webots is a read-only historian consumer and displays representative
animation nodes rather than each live-cell part coordinate. Its console log
prints the repository default DB path literally, so an isolated DB must be
confirmed by comparing the screenshot value with the selected historian.

The tests and runtime proofs validate this software demonstration only. They
are not a safety certification or a substitute for real-machine commissioning.
