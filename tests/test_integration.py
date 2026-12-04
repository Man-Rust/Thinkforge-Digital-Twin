import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from bridge.plc_bridge import PLCBridge
from data.db import (
    init_db,
    log_telemetry,
    log_event,
    get_latest_telemetry,
    get_recent_events,
)


class TestPLCAndHistorianIntegration(unittest.TestCase):
    def test_sqlite_wal_historian(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.db"
            init_db(db_path)
            log_telemetry(
                {
                    "system_start": True,
                    "conveyor_run": True,
                    "active_speed_mm_s": 250,
                    "proposed_speed_mm_s": 250,
                    "production_count": 7,
                    "e_stop": False,
                    "fault_s2": False,
                    "ai_speed_rejected": False,
                },
                db_path=db_path,
            )
            log_event("AI_SPEED_REJECTED", "Rejected 900 mm/s", severity="WARNING", db_path=db_path)

            latest = get_latest_telemetry(db_path=db_path)
            events = get_recent_events(limit=5, db_path=db_path)
            self.assertIsNotNone(latest)
            self.assertEqual(latest["active_speed_mm_s"], 250)
            self.assertEqual(latest["production_count"], 7)
            self.assertEqual(events[0]["event_type"], "AI_SPEED_REJECTED")

    def test_mock_plc_safety_and_rising_edge_counting(self):
        # The documented demo port may already be serving a user's PLC. Run
        # this isolated test mock on a temporary local port instead.
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        env = os.environ.copy()
        env["THINKFORGE_MODBUS_PORT"] = str(port)
        proc = subprocess.Popen(
            [sys.executable, "bridge/mock_plc.py"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
        )
        time.sleep(0.8)
        plc = PLCBridge(port=port)
        try:
            plc.write_coil("System_Start", True)
            time.sleep(0.15)
            self.assertTrue(plc.read_coil("Conveyor_Run"))

            ok = plc.propose_ai_speed(220)
            self.assertTrue(ok["accepted"])
            self.assertEqual(ok["active_speed_mm_s"], 220)

            bad = plc.propose_ai_speed(900)
            self.assertTrue(bad["rejected"])
            self.assertEqual(bad["active_speed_mm_s"], 220)

            for _ in range(3):
                plc.pulse_part_exit()
            self.assertEqual(plc.read_register("Production_Count"), 3)

            plc.write_coil("Fault_S2", True)
            time.sleep(0.15)
            self.assertFalse(plc.read_coil("Conveyor_Run"))

            plc.write_coil("Fault_S2", False)
            time.sleep(0.15)
            self.assertFalse(plc.read_coil("Conveyor_Run"))

            # Match OpenPLC recovery: clear the fault, reset Start low, then
            # deliberately start again.
            plc.write_coil("System_Start", False)
            time.sleep(0.15)
            plc.write_coil("System_Start", True)
            time.sleep(0.15)
            self.assertTrue(plc.read_coil("Conveyor_Run"))

            plc.write_coil("E_Stop", True)
            time.sleep(0.15)
            self.assertFalse(plc.read_coil("Conveyor_Run"))
        finally:
            plc.close()
            proc.terminate()
            proc.wait(timeout=3)


if __name__ == "__main__":
    unittest.main()
