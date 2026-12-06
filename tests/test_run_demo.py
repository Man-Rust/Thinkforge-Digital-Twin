from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import run_demo


class FakeProcess:
    def __init__(self, returncode=None, index=0, events=None):
        self.returncode = returncode
        self.index = index
        self.events = events if events is not None else []
        self.signals = []
        self.terminated = False
        self.killed = False

    def poll(self):
        return self.returncode

    def send_signal(self, sig):
        self.signals.append(sig)
        self.events.append(self.index)
        self.returncode = 0

    def terminate(self):
        self.terminated = True
        self.returncode = 0

    def kill(self):
        self.killed = True
        self.returncode = -9

    def wait(self, timeout=None):
        if self.returncode is None:
            raise subprocess.TimeoutExpired("fake-process", timeout)
        return self.returncode


class ProcessFactory:
    def __init__(self):
        self.calls = []
        self.processes = []
        self.cleanup_events = []

    def __call__(self, command, **kwargs):
        process = FakeProcess(index=len(self.processes), events=self.cleanup_events)
        self.calls.append((command, kwargs))
        self.processes.append(process)
        return process


class TestRunDemo(unittest.TestCase):
    def test_argument_parsing_defaults_to_scada_ui_and_port_8080(self):
        args = run_demo.build_parser().parse_args([])
        self.assertEqual(args.mode, "check")
        self.assertEqual(args.ui, "scada")
        self.assertEqual(args.port, 8080)

        args = run_demo.build_parser().parse_args(
            ["--mode", "mock", "--ui", "scada", "--port", "8123"]
        )
        self.assertEqual((args.mode, args.ui, args.port), ("mock", "scada", 8123))

    def test_invalid_port_is_rejected_by_argument_parser(self):
        with self.assertRaises(SystemExit):
            run_demo.build_parser().parse_args(["--port", "70000"])

    def test_mock_scada_starts_only_mock_and_scada_processes(self):
        factory = ProcessFactory()
        with patch.object(run_demo, "check_port", return_value=False), patch.object(
            run_demo, "_wait_for_port"
        ), patch.object(run_demo, "_wait_for_scada_http"), patch.object(
            run_demo,
            "verify_scada_http",
            return_value={"health": {"ok": True, "plc_connected": True}, "module_count": 6},
        ), patch.object(run_demo, "_monitor_processes", return_value=0):
            result = run_demo.launch_stack("mock", "scada", 8080, process_factory=factory)

        self.assertEqual(result, 0)
        self.assertEqual(len(factory.calls), 2)
        self.assertEqual(Path(factory.calls[0][0][1]).parts[-2:], ("bridge", "mock_plc.py"))
        server_command = factory.calls[1][0]
        self.assertEqual(server_command[1:3], ["-m", "scada.server"])
        self.assertIn("mock", server_command)
        self.assertNotIn("plc_bridge.py", " ".join(server_command))
        self.assertTrue(all(process.signals for process in factory.processes))

    def test_openplc_scada_uses_contract_endpoint_without_mock_or_bridge(self):
        factory = ProcessFactory()
        with patch.object(run_demo, "check_port", return_value=False), patch.object(
            run_demo, "_wait_for_scada_http"
        ), patch.object(
            run_demo,
            "verify_scada_http",
            return_value={"health": {"ok": True, "plc_connected": False}, "module_count": 6},
        ), patch.object(run_demo, "_monitor_processes", return_value=0):
            result = run_demo.launch_stack("openplc", "scada", 8080, process_factory=factory)

        self.assertEqual(result, 0)
        self.assertEqual(len(factory.calls), 1)
        command = factory.calls[0][0]
        self.assertIn("openplc", command)
        self.assertIn("--modbus-port", command)
        self.assertEqual(command[command.index("--modbus-port") + 1], "1502")
        self.assertNotIn("mock_plc.py", " ".join(command))
        self.assertNotIn("plc_bridge.py", " ".join(command))

    def test_streamlit_fallback_starts_existing_bridge_and_dashboard(self):
        factory = ProcessFactory()
        with tempfile.TemporaryDirectory(prefix="thinkforge-streamlit-") as temp_dir:
            db_path = Path(temp_dir) / "streamlit.sqlite3"
            with patch.object(run_demo, "check_port", return_value=False), patch.object(
                run_demo, "_wait_for_port"
            ), patch.object(run_demo, "_wait_for_http_root"), patch.object(
                run_demo, "_monitor_processes", return_value=0
            ):
                result = run_demo.launch_stack(
                    "mock", "streamlit", 8501, db_path, process_factory=factory
                )

        self.assertEqual(result, 0)
        commands = [call[0] for call in factory.calls]
        self.assertIn("mock_plc.py", " ".join(commands[0]))
        self.assertIn("plc_bridge.py", " ".join(commands[1]))
        self.assertIn("streamlit", commands[2])
        self.assertIn("8501", commands[2])
        flattened = " ".join(part for command in commands for part in command)
        self.assertNotIn("scada.server", flattened)
        expected_db_path = str(db_path.resolve())
        self.assertTrue(
            all(call[1]["env"]["THINKFORGE_DB_PATH"] == expected_db_path for call in factory.calls)
        )

    def test_custom_http_port_is_passed_to_scada_server(self):
        factory = ProcessFactory()
        with patch.object(run_demo, "check_port", return_value=False), patch.object(
            run_demo, "_wait_for_scada_http"
        ), patch.object(
            run_demo,
            "verify_scada_http",
            return_value={"health": {"ok": True, "plc_connected": True}, "module_count": 6},
        ), patch.object(run_demo, "_monitor_processes", return_value=0):
            run_demo.launch_stack("openplc", "scada", 8787, process_factory=factory)
        command = factory.calls[0][0]
        self.assertEqual(command[command.index("--port") + 1], "8787")

    def test_check_mode_dispatches_to_health_check(self):
        with patch.object(run_demo, "run_health_check", return_value=7) as health_check:
            self.assertEqual(run_demo.main(["--mode", "check"]), 7)
        health_check.assert_called_once_with()

    def test_startup_failure_stops_all_children_started_so_far(self):
        factory = ProcessFactory()
        with patch.object(run_demo, "check_port", return_value=False), patch.object(
            run_demo, "_wait_for_port"
        ), patch.object(
            run_demo,
            "_wait_for_scada_http",
            side_effect=run_demo.LaunchError("server exited before readiness"),
        ):
            result = run_demo.launch_stack("mock", "scada", 8080, process_factory=factory)

        self.assertEqual(result, 1)
        self.assertEqual(len(factory.processes), 2)
        self.assertTrue(all(process.signals for process in factory.processes))

    def test_cleanup_stops_children_in_reverse_start_order(self):
        factory = ProcessFactory()
        with patch.object(run_demo, "check_port", return_value=False), patch.object(
            run_demo, "_wait_for_port"
        ), patch.object(run_demo, "_wait_for_http_root"), patch.object(
            run_demo, "_monitor_processes", return_value=0
        ):
            self.assertEqual(
                run_demo.launch_stack("mock", "streamlit", 8501, process_factory=factory), 0
            )
        self.assertEqual(len(factory.processes), 3)
        self.assertTrue(all(process.signals for process in factory.processes))
        self.assertEqual(factory.cleanup_events, [2, 1, 0])

    def test_mock_process_exit_keeps_scada_alive_for_plc_reconnect(self):
        class ExitsAfterOnePoll(FakeProcess):
            def __init__(self):
                super().__init__()
                self.poll_count = 0

            def poll(self):
                self.poll_count += 1
                return None if self.poll_count == 1 else 0

        exited_mock = FakeProcess(returncode=1)
        live_then_exited_server = ExitsAfterOnePoll()
        with patch.object(run_demo.time, "sleep"):
            self.assertEqual(
                run_demo._monitor_processes(
                    [("Mock PLC", exited_mock), ("SCADA server", live_then_exited_server)]
                ),
                0,
            )

    def test_mock_mode_refuses_to_attach_to_unknown_modbus_listener(self):
        factory = ProcessFactory()
        with patch.object(run_demo, "check_port", side_effect=[False, True]):
            result = run_demo.launch_stack("mock", "scada", 8080, process_factory=factory)
        self.assertEqual(result, 1)
        self.assertEqual(factory.calls, [])

    def test_health_check_uses_isolated_sqlite_database(self):
        from data.db import DEFAULT_DB_PATH

        before = DEFAULT_DB_PATH.exists()
        # The direct database smoke check must never target the project DB.
        run_demo._database_smoke_check()
        self.assertEqual(DEFAULT_DB_PATH.exists(), before)


if __name__ == "__main__":
    unittest.main()
