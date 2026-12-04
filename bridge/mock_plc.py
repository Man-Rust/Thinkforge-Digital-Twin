import json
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

server = ModbusServer(
    host=modbus["host"],
    port=modbus["port"],
    no_block=True,
)

def set_coil(name, value):
    server.data_bank.set_coils(coils[name], [bool(value)])

def set_register(name, value):
    server.data_bank.set_holding_registers(registers[name], [int(value)])

def initialize_plc():
    for name in coils:
        set_coil(name, False)

    set_register("AI_Proposed_Speed", limits["default_speed"])
    set_register("Active_Speed", limits["default_speed"])
    set_register("Production_Count", 0)

if __name__ == "__main__":
    initialize_plc()
    print(f"Starting mock PLC at {modbus['host']}:{modbus['port']}")
    print("Press Ctrl+C to stop.")

    try:
        server.start()
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopping mock PLC...")
    finally:
        server.stop()