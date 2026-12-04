import json
import os
import time
from pathlib import Path

from pyModbusTCP.server import ModbusServer

ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = ROOT / "config" / "contract.json"

with CONTRACT_PATH.open("r", encoding="utf-8") as file:
    contract = json.load(file)

modbus = contract["modbus"]
coils = modbus["coils"]
registers = modbus["holding_registers"]
limits = contract["safety_limits_mm_s"]

MIN_SPEED = int(limits["min_speed"])
MAX_SPEED = int(limits["max_speed"])
DEFAULT_SPEED = int(limits["default_speed"])
SCAN_CYCLE_S = 0.05
SERVER_PORT = int(os.environ.get("THINKFORGE_MODBUS_PORT", modbus["port"]))

server = ModbusServer(
    host=modbus["host"],
    port=SERVER_PORT,
    no_block=True,
)


def get_coil(name: str) -> bool:
    res = server.data_bank.get_coils(coils[name], 1)
    return bool(res[0]) if res else False


def set_coil(name: str, value: bool) -> None:
    server.data_bank.set_coils(coils[name], [bool(value)])


def get_register(name: str) -> int:
    res = server.data_bank.get_holding_registers(registers[name], 1)
    return int(res[0]) if res else 0


def set_register(name: str, value: int) -> None:
    server.data_bank.set_holding_registers(registers[name], [int(value)])


def initialize_plc() -> None:
    for name in coils:
        set_coil(name, False)
    set_register("AI_Proposed_Speed", DEFAULT_SPEED)
    set_register("Active_Speed", DEFAULT_SPEED)
    set_register("Production_Count", 0)


def run_scan_loop() -> None:
    prev_part_pulse = False
    active_speed = DEFAULT_SPEED
    prod_count = 0
    safety_latched = False

    while True:
        system_start = get_coil("System_Start")
        e_stop = get_coil("E_Stop")
        fault_s2 = get_coil("Fault_S2")
        ai_apply = get_coil("AI_Apply_Cmd")
        part_pulse = get_coil("Part_Exit_Pulse")

        # 1. Match OpenPLC's latched safety reset: clear faults, take Start low,
        # then deliberately start again. The PLC owns Conveyor_Run.
        if e_stop or fault_s2:
            safety_latched = True
        if safety_latched and not e_stop and not fault_s2 and not system_start:
            safety_latched = False
        safe_to_run = system_start and (not e_stop) and (not fault_s2) and (not safety_latched)
        set_coil("Conveyor_Run", safe_to_run)

        # 2. Strict AI speed validation (reject out-of-range; never saturate 900 -> 600)
        if ai_apply:
            proposed = get_register("AI_Proposed_Speed")
            if e_stop or fault_s2 or safety_latched:
                set_coil("AI_Speed_Rejected", True)
                print(f"[MockPLC] REJECTED speed {proposed} mm/s (Safety interlock active)")
            elif MIN_SPEED <= proposed <= MAX_SPEED:
                active_speed = proposed
                set_register("Active_Speed", active_speed)
                set_coil("AI_Speed_Rejected", False)
                print(f"[MockPLC] ACCEPTED AI speed -> Active_Speed={active_speed} mm/s")
            else:
                set_coil("AI_Speed_Rejected", True)
                print(
                    f"[MockPLC] REJECTED unsafe speed {proposed} mm/s "
                    f"(allowed {MIN_SPEED}-{MAX_SPEED}); preserved {active_speed} mm/s"
                )
            set_coil("AI_Apply_Cmd", False)

        # Keep PLC-owned outputs authoritative every scan cycle
        set_register("Active_Speed", active_speed)

        # 3. Rising-edge production counter on Part_Exit_Pulse (coil 10)
        if part_pulse and not prev_part_pulse:
            prod_count += 1
            set_register("Production_Count", prod_count)
        prev_part_pulse = part_pulse
        set_register("Production_Count", prod_count)

        time.sleep(SCAN_CYCLE_S)


if __name__ == "__main__":
    initialize_plc()
    print(f"Starting deterministic Mock PLC at {modbus['host']}:{SERVER_PORT} (50 ms scan)")
    print(f"Safety limits: {MIN_SPEED}-{MAX_SPEED} mm/s | Default: {DEFAULT_SPEED} mm/s")
    print("Press Ctrl+C to stop.")

    try:
        server.start()
        run_scan_loop()
    except KeyboardInterrupt:
        print("\nStopping Mock PLC...")
    finally:
        server.stop()
