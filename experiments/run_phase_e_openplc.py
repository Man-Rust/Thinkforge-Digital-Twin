"""Record the real OpenPLC run of the Phase E six-step safety proof.

This runner accepts only an OpenPLC-backed SCADA health response. Its output
is separate from the Mock PLC proof and refuses to replace either evidence
file. Run it only against a software OpenPLC runtime, never real machinery.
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
EXPECTED_STEPS = (
    "Start line",
    "Valid speed",
    "Unsafe speed",
    "Station 2 fault",
    "Recovery",
    "E-stop",
)
KPI_COLUMNS = (
    "throughput_pph", "makespan_s", "avg_wait_s", "utilization_pct",
    "downtime_s", "energy_per_part_wh",
)


def request_json(url: str, *, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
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
    with sqlite3.connect(str(db_path), timeout=2.0) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            "SELECT id, ts, event_type, severity, details, active_speed_mm_s, production_count "
            "FROM events WHERE id > ? ORDER BY id ASC", (after_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def latest_telemetry(db_path: Path) -> dict:
    with sqlite3.connect(str(db_path), timeout=2.0) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute("SELECT * FROM telemetry ORDER BY id DESC LIMIT 1").fetchone()
    if row is None:
        raise RuntimeError("No historian telemetry was captured after the OpenPLC proof.")
    return dict(row)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:18081")
    parser.add_argument("--db-path", required=True, type=Path)
    parser.add_argument(
        "--output-csv",
        type=Path,
        default=Path("experiments/results/phase_e_20261206/exp06_openplc_safety.csv"),
    )
    parser.add_argument("--timeout-s", type=float, default=30.0)
    args = parser.parse_args()

    db_path = args.db_path.expanduser().resolve()
    output_csv = args.output_csv if args.output_csv.is_absolute() else ROOT / args.output_csv
    output_json = output_csv.with_suffix(".json")
    if not db_path.is_file():
        parser.error(f"historian does not exist: {db_path}")
    if output_csv.exists() or output_json.exists():
        parser.error(f"refusing to overwrite OpenPLC evidence: {output_csv} or {output_json}")

    base_url = args.base_url.rstrip("/")
    status, health = request_json(f"{base_url}/api/health")
    if status != 200 or health.get("backend_mode") != "openplc" or not health.get("plc_connected"):
        parser.error("This experiment requires a connected SCADA OpenPLC backend; no test was started.")
    connection = sqlite3.connect(str(db_path), timeout=2.0)
    try:
        last_event_id = int(connection.execute("SELECT COALESCE(MAX(id), 0) FROM events").fetchone()[0])
    finally:
        connection.close()

    status, accepted = request_json(f"{base_url}/api/exp4/run", method="POST", body={})
    if status != 202:
        raise RuntimeError(f"OpenPLC safety proof request was not accepted: {accepted}")

    deadline = time.monotonic() + args.timeout_s
    events: list[dict] = []
    while time.monotonic() < deadline:
        new_events = read_events(db_path, last_event_id)
        proof_events = [
            event for event in new_events
            if event["event_type"] in {"EXP4_STEP_PASSED", "EXP4_FAILED"}
        ]
        if any(event["event_type"] == "EXP4_FAILED" for event in proof_events):
            raise RuntimeError(f"OpenPLC safety proof failed: {proof_events[-1]['details']}")
        events = [event for event in proof_events if event["event_type"] == "EXP4_STEP_PASSED"]
        if len(events) >= len(EXPECTED_STEPS):
            events = events[:len(EXPECTED_STEPS)]
            break
        time.sleep(0.15)
    else:
        raise RuntimeError(f"Timed out waiting for six OpenPLC proof events; observed {len(events)}.")

    deadline = time.monotonic() + 5.0
    telemetry = latest_telemetry(db_path)
    while time.monotonic() < deadline and not (
        int(telemetry["system_start"]) == 0
        and int(telemetry["conveyor_run"]) == 0
        and int(telemetry["e_stop"]) == 0
        and int(telemetry["fault_s2"]) == 0
        and int(telemetry["active_speed_mm_s"]) == 250
    ):
        time.sleep(0.1)
        telemetry = latest_telemetry(db_path)
    actual_steps = []
    for index, event in enumerate(events, start=1):
        prefix = f"Step {index}: "
        details = str(event["details"])
        if not details.startswith(prefix):
            raise RuntimeError(f"Unexpected OpenPLC event sequence: {details}")
        actual_steps.append(details[len(prefix):].split(" — ", 1)[0])
    if tuple(actual_steps) != EXPECTED_STEPS:
        raise RuntimeError(f"Unexpected OpenPLC safety steps: {actual_steps}")
    final_state = {
        key: int(telemetry[key])
        for key in ("system_start", "conveyor_run", "active_speed_mm_s", "e_stop", "fault_s2")
    }
    if final_state != {
        "system_start": 0,
        "conveyor_run": 0,
        "active_speed_mm_s": 250,
        "e_stop": 0,
        "fault_s2": 0,
    }:
        raise RuntimeError(f"OpenPLC did not finish in the expected stopped, safe state: {final_state}")

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    columns = [
        "experiment_id", "status", "backend_mode", "step", "step_name", "details",
        "evidence_source", "final_system_start", "final_conveyor_run",
        "final_active_speed_mm_s", "final_e_stop", "final_fault_s2",
        *KPI_COLUMNS, "baseline_comparison",
    ]
    with output_csv.open("x", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        for index, event in enumerate(events, start=1):
            row = {
                "experiment_id": "EXP06_OPENPLC_SAFETY",
                "status": "PASS",
                "backend_mode": "openplc",
                "step": index,
                "step_name": EXPECTED_STEPS[index - 1],
                "details": event["details"],
                "evidence_source": "SCADA EXP4_STEP_PASSED event + OpenPLC historian telemetry",
                "final_system_start": final_state["system_start"],
                "final_conveyor_run": final_state["conveyor_run"],
                "final_active_speed_mm_s": final_state["active_speed_mm_s"],
                "final_e_stop": final_state["e_stop"],
                "final_fault_s2": final_state["fault_s2"],
                "baseline_comparison": "N/A: PLC control proof; no batch KPI simulation was run.",
            }
            row.update({column: "N/A" for column in KPI_COLUMNS})
            writer.writerow(row)

    with output_json.open("x", encoding="utf-8") as file:
        json.dump(
            {
                "experiment_id": "EXP06_OPENPLC_SAFETY",
                "status": "PASS",
                "backend_mode": "openplc",
                "openplc_verified": True,
                "steps": events,
                "final_telemetry": telemetry,
                "health": health,
                "historian": str(db_path),
                "recorded_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            },
            file,
            indent=2,
        )
    print(f"OpenPLC safety proof: 6/6 PASS; backend={health['backend_mode']}")
    print(f"CSV: {output_csv}")
    print(f"Evidence: {output_json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
