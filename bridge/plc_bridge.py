import argparse
import json
import os
import time
from pathlib import Path

from pyModbusTCP.client import ModbusClient
from data.db import init_db, log_event, log_telemetry

ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = ROOT / "config" / "contract.json"

with CONTRACT_PATH.open("r", encoding="utf-8") as file:
    contract = json.load(file)

modbus = contract["modbus"]
modbus["host"] = os.environ.get("THINKFORGE_MODBUS_HOST", modbus["host"]).strip() or modbus["host"]
modbus["port"] = int(os.environ.get("THINKFORGE_MODBUS_PORT", modbus["port"]))
coils = modbus["coils"]
registers = modbus["holding_registers"]
limits = contract["safety_limits_mm_s"]


class PLCBridge:
    def __init__(self, host: str | None = None, port: int | None = None):
        self.client = ModbusClient(
            host=host or modbus["host"],
            port=modbus["port"] if port is None else port,
            auto_open=True,
            # Keep the TCP session open across the poller's individual coil and
            # register reads. Closing every request at 250 ms polling frequency
            # creates thousands of Windows TIME_WAIT sockets and can exhaust
            # the local ephemeral port range during a long demo.
            auto_close=False,
            timeout=3,
        )

    def read_coil(self, name: str) -> bool:
        result = self.client.read_coils(coils[name], 1)
        if result is None:
            raise ConnectionError(f"Could not read coil: {name}")
        return bool(result[0])

    def write_coil(self, name: str, value: bool) -> None:
        result = self.client.write_single_coil(coils[name], bool(value))
        if not result:
            raise ConnectionError(f"Could not write coil: {name}")

    def read_register(self, name: str) -> int:
        result = self.client.read_holding_registers(registers[name], 1)
        if result is None:
            raise ConnectionError(f"Could not read register: {name}")
        return int(result[0])

    def write_register(self, name: str, value: int) -> None:
        val = int(value)
        if not (0 <= val <= 65535):
            raise ValueError(f"Modbus 16-bit register value out of range: {val}")
        # Intentionally do NOT block out-of-range speeds here: OpenPLC/MockPLC is
        # the sole safety authority and must receive unsafe values (e.g. 900 mm/s)
        # to raise AI_Speed_Rejected (coil 3).
        result = self.client.write_single_register(registers[name], val)
        if not result:
            raise ConnectionError(f"Could not write register: {name}")

    def read_all_state(self) -> dict:
        return {
            "plc_connected": True,
            "system_start": self.read_coil("System_Start"),
            "conveyor_run": self.read_coil("Conveyor_Run"),
            "ai_apply_cmd": self.read_coil("AI_Apply_Cmd"),
            "ai_speed_rejected": self.read_coil("AI_Speed_Rejected"),
            "e_stop": self.read_coil("E_Stop"),
            "fault_s2": self.read_coil("Fault_S2"),
            "active_speed_mm_s": self.read_register("Active_Speed"),
            "proposed_speed_mm_s": self.read_register("AI_Proposed_Speed"),
            "production_count": self.read_register("Production_Count"),
        }

    def propose_ai_speed(self, speed_mm_s: int, settle_s: float = 0.15) -> dict:
        """Write AI_Proposed_Speed (1024) BEFORE triggering AI_Apply_Cmd (coil 2)."""
        self.write_register("AI_Proposed_Speed", int(speed_mm_s))
        self.write_coil("AI_Apply_Cmd", True)
        time.sleep(settle_s)
        rejected = self.read_coil("AI_Speed_Rejected")
        active = self.read_register("Active_Speed")
        return {
            "proposed_speed_mm_s": int(speed_mm_s),
            "active_speed_mm_s": active,
            "rejected": rejected,
            "accepted": not rejected,
        }

    def pulse_part_exit(self, hold_s: float = 0.08) -> None:
        """Send a clean rising edge on Part_Exit_Pulse (coil 10) for PLC counting."""
        self.write_coil("Part_Exit_Pulse", True)
        time.sleep(hold_s)
        self.write_coil("Part_Exit_Pulse", False)
        time.sleep(hold_s)

    def close(self) -> None:
        self.client.close()


def _detect_and_log_events(prev: dict | None, curr: dict) -> None:
    if prev is None:
        log_event(
            "BRIDGE_CONNECTED",
            f"Connected to PLC at {modbus['host']}:{modbus['port']}",
            active_speed_mm_s=curr["active_speed_mm_s"],
            production_count=curr["production_count"],
        )
        return

    spd = curr["active_speed_mm_s"]
    cnt = curr["production_count"]

    if curr["system_start"] != prev["system_start"]:
        ev = "SYSTEM_STARTED" if curr["system_start"] else "SYSTEM_STOPPED"
        log_event(ev, f"System_Start={curr['system_start']}", active_speed_mm_s=spd, production_count=cnt)

    if curr["conveyor_run"] != prev["conveyor_run"]:
        ev = "CONVEYOR_STARTED" if curr["conveyor_run"] else "CONVEYOR_STOPPED"
        log_event(ev, f"Conveyor_Run={curr['conveyor_run']}", active_speed_mm_s=spd, production_count=cnt)

    if curr["active_speed_mm_s"] != prev["active_speed_mm_s"]:
        log_event(
            "AI_SPEED_APPLIED",
            f"Active_Speed changed {prev['active_speed_mm_s']} -> {spd} mm/s",
            active_speed_mm_s=spd,
            production_count=cnt,
        )

    if curr["ai_speed_rejected"] and not prev["ai_speed_rejected"]:
        log_event(
            "AI_SPEED_REJECTED",
            f"PLC rejected proposed speed {curr['proposed_speed_mm_s']} mm/s; kept {spd} mm/s",
            severity="WARNING",
            active_speed_mm_s=spd,
            production_count=cnt,
        )

    if curr["e_stop"] != prev["e_stop"]:
        ev = "E_STOP_ACTIVATED" if curr["e_stop"] else "E_STOP_CLEARED"
        sev = "CRITICAL" if curr["e_stop"] else "INFO"
        log_event(ev, f"E_Stop={curr['e_stop']}", severity=sev, active_speed_mm_s=spd, production_count=cnt)

    if curr["fault_s2"] != prev["fault_s2"]:
        ev = "FAULT_S2_DETECTED" if curr["fault_s2"] else "FAULT_S2_CLEARED"
        sev = "WARNING" if curr["fault_s2"] else "INFO"
        log_event(ev, f"Fault_S2={curr['fault_s2']}", severity=sev, active_speed_mm_s=spd, production_count=cnt)

    if curr["production_count"] > prev["production_count"]:
        delta = curr["production_count"] - prev["production_count"]
        log_event(
            "PART_COMPLETED",
            f"+{delta} part(s) completed (total={cnt})",
            active_speed_mm_s=spd,
            production_count=cnt,
        )


def run_poller(interval_s: float = 0.25) -> None:
    init_db()
    plc = PLCBridge()
    prev_state: dict | None = None
    print(f"[PLCBridge] Polling {modbus['host']}:{modbus['port']} every {int(interval_s * 1000)} ms -> SQLite WAL")

    try:
        while True:
            try:
                state = plc.read_all_state()
                log_telemetry(state)
                _detect_and_log_events(prev_state, state)
                prev_state = state
            except Exception as exc:
                print(f"[PLCBridge] Read warning (retrying): {exc}")
                log_telemetry({
                    "plc_connected": False,
                    "system_start": False,
                    "conveyor_run": False,
                    "active_speed_mm_s": prev_state["active_speed_mm_s"] if prev_state else limits["default_speed"],
                    "proposed_speed_mm_s": prev_state["proposed_speed_mm_s"] if prev_state else limits["default_speed"],
                    "production_count": prev_state["production_count"] if prev_state else 0,
                    "e_stop": False,
                    "fault_s2": False,
                    "ai_speed_rejected": False,
                })
                log_event("BRIDGE_COMM_ERROR", str(exc), severity="ERROR")
                time.sleep(1.0)
            time.sleep(interval_s)
    except KeyboardInterrupt:
        print("\n[PLCBridge] Poller stopped.")
    finally:
        plc.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="ThinkForge Modbus TCP Bridge & SQLite Historian")
    parser.add_argument("--once", action="store_true", help="Run a single connection check and exit")
    parser.add_argument("--interval", type=float, default=0.25, help="Polling interval in seconds (default 0.25)")
    args = parser.parse_args()

    if args.once:
        plc = PLCBridge()
        try:
            print("PLC state snapshot:", plc.read_all_state())
        finally:
            plc.close()
    else:
        run_poller(interval_s=args.interval)
