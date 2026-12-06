import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import run_demo
from scada.server import create_app


class TestMultiLaptopLANMode(unittest.TestCase):
    def test_cli_lan_flags_preserve_single_laptop_defaults(self):
        defaults = run_demo.build_parser().parse_args([])
        self.assertEqual(defaults.host, "127.0.0.1")
        self.assertIsNone(defaults.plc_host)
        self.assertIsNone(defaults.plc_port)

        lan_args = run_demo.build_parser().parse_args(
            ["--mode", "openplc", "--host", "0.0.0.0", "--plc-host", "192.168.43.10", "--plc-port", "1502"]
        )
        self.assertEqual(lan_args.host, "0.0.0.0")
        self.assertEqual(lan_args.plc_host, "192.168.43.10")
        self.assertEqual(lan_args.plc_port, 1502)

    def test_env_override_for_modbus_host_and_port(self):
        with mock.patch.dict(os.environ, {"THINKFORGE_MODBUS_HOST": "192.168.10.22", "THINKFORGE_MODBUS_PORT": "15502"}):
            host, port = run_demo.get_modbus_settings()
            self.assertEqual(host, "192.168.10.22")
            self.assertEqual(port, 15502)

    def test_mock_mode_rejects_remote_plc_host(self):
        rc = run_demo.launch_stack("mock", "scada", 18099, plc_host="192.168.1.99")
        self.assertNotEqual(rc, 0)

    def test_readonly_telemetry_latest_endpoint_for_webots(self):
        from starlette.testclient import TestClient

        port = run_demo._free_tcp_port("127.0.0.1")
        env = os.environ.copy()
        env["PYTHONPATH"] = str(run_demo.ROOT_DIR) + os.pathsep + env.get("PYTHONPATH", "")
        env["THINKFORGE_MODBUS_PORT"] = str(port)
        proc = subprocess.Popen(
            [sys.executable, str(run_demo.ROOT_DIR / "bridge" / "mock_plc.py")],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            run_demo._wait_for_port("127.0.0.1", port, proc, "Mock PLC test instance", 5.0)
            with tempfile.TemporaryDirectory() as tmpdir:
                db_path = Path(tmpdir) / "lan_test.db"
                app = create_app(mode="mock", host="127.0.0.1", modbus_port=port, db_path=db_path, poll_interval_s=0.05)
                with TestClient(app) as client:
                    resp = None
                    for _ in range(30):
                        resp = client.get("/api/telemetry/latest")
                        if resp.status_code == 200 and resp.json()["telemetry"]["plc_connected"]:
                            break
                        time.sleep(0.05)

                    self.assertIsNotNone(resp)
                    self.assertEqual(resp.status_code, 200)
                    body = resp.json()
                    self.assertTrue(body["ok"])
                    tel = body["telemetry"]
                    self.assertTrue(tel["plc_connected"])
                    self.assertTrue(tel["telemetry_fresh"])
                    for key in (
                        "ts", "system_start", "conveyor_run", "e_stop",
                        "fault_s2", "ai_speed_rejected", "active_speed_mm_s",
                        "proposed_speed_mm_s", "production_count",
                    ):
                        self.assertIn(key, tel)
                    self.assertEqual(tel["active_speed_mm_s"], 350)
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()


if __name__ == "__main__":
    unittest.main()
