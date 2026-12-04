import json
from pathlib import Path

from pyModbusTCP.client import ModbusClient


ROOT = Path(__file__).resolve().parents[1]
CONTRACT_PATH = ROOT / "config" / "contract.json"

with CONTRACT_PATH.open("r", encoding="utf-8") as file:
    contract = json.load(file)

modbus = contract["modbus"]
coils = modbus["coils"]
registers = modbus["holding_registers"]
limits = contract["safety_limits_mm_s"]


class PLCBridge:
    def __init__(self):
        self.client = ModbusClient(
            host=modbus["host"],
            port=modbus["port"],
            auto_open=True,
            auto_close=True,
            timeout=3,
        )

    def read_coil(self, name):
        result = self.client.read_coils(coils[name], 1)
        if result is None:
            raise ConnectionError(f"Could not read coil: {name}")
        return result[0]

    def write_coil(self, name, value):
        result = self.client.write_single_coil(coils[name], bool(value))
        if not result:
            raise ConnectionError(f"Could not write coil: {name}")

    def read_register(self, name):
        result = self.client.read_holding_registers(registers[name], 1)
        if result is None:
            raise ConnectionError(f"Could not read register: {name}")
        return result[0]

    def write_register(self, name, value):
        if name == "AI_Proposed_Speed":
            if not limits["min_speed"] <= value <= limits["max_speed"]:
                raise ValueError(
                    f"Speed must be between {limits['min_speed']} and "
                    f"{limits['max_speed']} mm/s"
                )

        result = self.client.write_single_register(registers[name], int(value))
        if not result:
            raise ConnectionError(f"Could not write register: {name}")

    def close(self):
        self.client.close()


if __name__ == "__main__":
    plc = PLCBridge()

    try:
        print("PLC connection test")
        print("System_Start:", plc.read_coil("System_Start"))
        print("Active_Speed:", plc.read_register("Active_Speed"))
        print("Production_Count:", plc.read_register("Production_Count"))
        print("Connection successful.")
    except Exception as error:
        print("PLC connection failed:", error)
    finally:
        plc.close()