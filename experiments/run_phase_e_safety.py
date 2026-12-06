"""Record Experiment 6 from a running SCADA Mock PLC proof sequence.

This script never connects to OpenPLC and labels all evidence as MOCK. It reads
the SCADA service's existing SQLite historian and refuses to overwrite output.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
EXPECTED = (
    "Start line",
    "Valid speed",
    "Unsafe speed",
    "Station 2 fault",
    "Recovery",
    "E-stop",
)
KPI_COLUMNS = (
    "throughput_pph",
    "makespan_s",
    "avg_wait_s",
    "utilization_pct",
    "downtime_s",
    "energy_per_part_wh",
)


def request_json(url: str, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
    payload = None if body is None else json.dumps(body).encode("utf-8")
    request = Request(url, data=payload, method=method)
    if payload is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with urlopen(request, timeout=5.0) as response:
            return response.status, json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {url}: {detail}") from exc
    except URLError as exc:
        raise RuntimeError(f"Could not reach SCADA at {url}: {exc.reason}") from exc


def read_events(db_path: Path, after_id: int) -> list[dict]:
    connection = sqlite3.connect(str(db_path), timeout=2.0)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            "SELECT id, ts, event_type, severity, details, active_speed_mm_s, production_count "
            "FROM events WHERE id > ? ORDER BY id ASC",
            (after_id,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        connection.close()


def read_latest_telemetry(db_path: Path) -> dict:
    connection = sqlite3.connect(str(db_path), timeout=2.0)
    connection.row_factory = sqlite3.Row
    try:
        row = connection.execute(
            "SELECT * FROM telemetry ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            raise RuntimeError("No telemetry row found after the safety proof.")
        return dict(row)
    finally:
        connection.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:18080")
    parser.add_argument("--db-path", required=True, type=Path)
    parser.add_argument(
        "--output-csv",
        type=Path,
        default=Path("experiments/results/phase_e_20261206/exp06_mock_plc_safety.csv"),
    )
    parser.add_argument("--timeout-s", type=float, default=30.0)
    args = parser.parse_args()

    db_path = args.db_path.expanduser().resolve()
    output_csv = args.output_csv if args.output_csv.is_absolute() else ROOT / args.output_csv
    if not db_path.is_file():
        parser.error(f"historian does not exist: {db_path}")
    if output_csv.exists():
        parser.error(f"refusing to overwrite existing safety evidence: {output_csv}")

    base_url = args.base_url.rstrip("/")
    status, health = request_json(f"{base_url}/api/health")
    if status != 200 or health.get("backend_mode") != "mock" or not health.get("plc_connected"):
        parser.error("Experiment 6 requires a connected SCADA Mock PLC backend; no test was started.")

    connection = sqlite3.connect(str(db_path), timeout=2.0)
    try:
        last_event_id = int(connection.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0])
    finally:
        connection.close()

    status, accepted = request_json(f"{base_url}/api/exp4/run", method="POST", body={})
    if status != 202:
        raise RuntimeError(f"Safety proof request was not accepted: {accepted}")

    deadline = time.monotonic() + args.timeout_s
    proof_events: list[dict] = []
    while time.monotonic() < deadline:
        new_events = read_events(db_path, last_event_id)
        proof_events = [
            event for event in new_events
            if event["event_type"] in {"EXP4_STEP_PASSED", "EXP4_FAILED"}
        ]
        if any(event["event_type"] == "EXP4_FAILED" for event in proof_events):
            raise RuntimeError(f"Mock PLC safety proof failed: {proof_events[-1]['details']}")
        passed = [event for event in proof_events if event["event_type"] == "EXP4_STEP_PASSED"]
        if len(passed) >= 6:
            proof_events = passed[:6]
            break
        time.sleep(0.15)
    else:
        raise RuntimeError(
            f"Timed out waiting for all six Mock PLC proof events; observed {len(proof_events)}."
        )

    final_conditions = (
        "system_start", "conveyor_run", "e_stop", "fault_s2", "active_speed_mm_s"
    )
    telemetry = read_latest_telemetry(db_path)
    while time.monotonic() < deadline and not (
        int(telemetry["system_start"]) == 0
        and int(telemetry["conveyor_run"]) == 0
        and int(telemetry["e_stop"]) == 0
        and int(telemetry["fault_s2"]) == 0
        and int(telemetry["active_speed_mm_s"]) == 250
    ):
        time.sleep(0.1)
        telemetry = read_latest_telemetry(db_path)
    details = [str(event["details"]) for event in proof_events]
    observed_names = []
    for step, detail in enumerate(details, start=1):
        prefix = f"Step {step}: "
        if not detail.startswith(prefix):
            raise RuntimeError(f"Unexpected safety event sequence: {detail}")
        observed_names.append(detail[len(prefix):].split(" — ", 1)[0])
    if tuple(observed_names) != EXPECTED:
        raise RuntimeError(f"Unexpected safety steps: {observed_names}")
    if int(telemetry["system_start"]) or int(telemetry["conveyor_run"]):
        raise RuntimeError(
            "Safety proof ended with the line commanded or running; "
            f"final telemetry={ {key: telemetry[key] for key in final_conditions} }"
        )
    if int(telemetry["e_stop"]) or int(telemetry["fault_s2"]):
        raise RuntimeError("Safety proof ended with an uncleared E-stop or S2 fault.")
    if int(telemetry["active_speed_mm_s"]) != 250:
        raise RuntimeError("The active PLC speed was not retained at 250 mm/s after 900 rejection.")

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    columns = [
        "experiment_id", "status", "backend_mode", "seed", "step", "step_name",
        "details", "objective", "configuration", "evidence_source",
        "final_system_start", "final_conveyor_run", "final_active_speed_mm_s",
        "final_e_stop", "final_fault_s2", *KPI_COLUMNS, "baseline_comparison",
    ]
    objective = (
        "Prove Mock PLC command sequencing: safe start, accepted 250 mm/s, rejected 900 mm/s "
        "with active-speed retention, S2 stop and safe recovery, and E-stop stop with deliberate restart required."
    )
    configuration = json.dumps(
        {
            "backend": "Mock PLC via SCADA REST API",
            "base_url": base_url,
            "modbus_connection": health.get("modbus_connection"),
            "historian": str(db_path),
            "expected_speed_mm_s": {"accepted": 250, "rejected": 900},
        },
        sort_keys=True,
    )
    with output_csv.open("x", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        for step, event in enumerate(proof_events, start=1):
            name = EXPECTED[step - 1]
            row = {
                "experiment_id": "EXP06_MOCK_PLC_SAFETY",
                "status": "PASS",
                "backend_mode": "mock",
                "seed": "N/A (control proof)",
                "step": step,
                "step_name": name,
                "details": event["details"],
                "objective": objective,
                "configuration": configuration,
                "evidence_source": "EXP4_STEP_PASSED SQLite event + final telemetry row",
                "final_system_start": int(telemetry["system_start"]),
                "final_conveyor_run": int(telemetry["conveyor_run"]),
                "final_active_speed_mm_s": int(telemetry["active_speed_mm_s"]),
                "final_e_stop": int(telemetry["e_stop"]),
                "final_fault_s2": int(telemetry["fault_s2"]),
                "baseline_comparison": "N/A: PLC control proof; no batch KPI simulation was run.",
            }
            row.update({column: "N/A" for column in KPI_COLUMNS})
            writer.writerow(row)

    manifest_path = output_csv.with_suffix(".json")
    with manifest_path.open("x", encoding="utf-8") as file:
        json.dump(
            {
                "experiment_id": "EXP06_MOCK_PLC_SAFETY",
                "status": "PASS",
                "backend_mode": "mock",
                "steps": proof_events,
                "final_telemetry": telemetry,
                "recorded_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "openplc_verified": False,
            },
            file,
            indent=2,
        )
    print(f"Mock PLC safety proof: 6/6 PASS; backend={health['backend_mode']}")
    print(f"CSV: {output_csv}")
    print(f"Evidence: {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
