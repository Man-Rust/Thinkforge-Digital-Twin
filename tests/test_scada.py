import unittest
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time

from data.db import get_latest_telemetry, get_optimizer_runs
from scada.server import create_app
from sim.live_cell import LiveCellSimulator

ROOT_DIR = Path(__file__).resolve().parents[1]


def plc_state(
    *,
    run: bool = True,
    speed: int = 600,
    powered: bool = True,
    connected: bool = True,
    e_stop: bool = False,
    fault_s2: bool = False,
) -> dict:
    return {
        "plc_connected": connected,
        "system_start": powered,
        "conveyor_run": run,
        "active_speed_mm_s": speed,
        "e_stop": e_stop,
        "fault_s2": fault_s2,
    }


class TestLiveCellSimulator(unittest.TestCase):
    def test_part_moves_linearly_through_all_stages_and_completes(self):
        completions = []
        cell = LiveCellSimulator(
            order=["A"], time_scale=1, on_part_complete=completions.append
        )
        cell.update_plc_state(plc_state())
        stages_seen = set()
        previous_x = -2.0

        for _ in range(1500):
            snapshot = cell.step(0.05)
            if snapshot["parts"]:
                part = snapshot["parts"][0]
                stages_seen.add(part["stage"])
                self.assertGreaterEqual(part["x_m"] + 1e-4, previous_x)
                previous_x = part["x_m"]
            if snapshot["completed_parts"] == 1:
                break

        self.assertEqual(snapshot["completed_parts"], 1)
        self.assertEqual(
            stages_seen,
            {
                "belt_in",
                "q1",
                "s1",
                "belt_12",
                "q2",
                "s2",
                "belt_23",
                "q3",
                "s3",
                "belt_out",
                "done",
            },
        )
        self.assertEqual(len(completions), 1)
        self.assertEqual(completions[0]["part_id"], 1)
        self.assertEqual(completions[0]["stage"], "done")
        self.assertAlmostEqual(completions[0]["x_m"], 6.0)
        self.assertGreater(snapshot["live_power_kw"], 0.0)
        self.assertGreater(snapshot["energy_kwh"], 0.0)
        self.assertGreater(snapshot["energy_per_part_wh"], 0.0)
        self.assertGreater(snapshot["live_throughput_pph"], 0.0)
        self.assertEqual(snapshot["changeovers"], 0)

    def test_positions_and_station_timers_freeze_but_idle_energy_accumulates(self):
        cell = LiveCellSimulator(order=["A"], time_scale=1)
        cell.update_plc_state(plc_state())
        before_halt = cell.step(1.0)
        self.assertTrue(before_halt["parts"])

        cell.update_plc_state(plc_state(run=False, powered=True))
        halted = cell.snapshot()
        after_halt = cell.step(2.0)

        self.assertEqual(after_halt["parts"], halted["parts"])
        self.assertAlmostEqual(
            after_halt["energy_kwh"] - halted["energy_kwh"],
            1.25 * 2.0 / 3600.0,
        )
        self.assertGreater(after_halt["live_power_kw"], 0.0)

        cell.update_plc_state(plc_state(run=False, powered=True, fault_s2=True))
        faulted = cell.snapshot()
        after_fault = cell.step(1.0)
        self.assertEqual(after_fault["parts"], faulted["parts"])

        cell.update_plc_state(plc_state(run=True, powered=True, e_stop=True))
        estopped = cell.snapshot()
        after_estop = cell.step(1.0)
        self.assertEqual(after_estop["parts"], estopped["parts"])

    def test_station_utilization_is_rolling_over_sixty_simulated_seconds(self):
        cell = LiveCellSimulator(order=["A"], time_scale=1)
        cell.update_plc_state(plc_state())
        active = cell.step(10.0)
        self.assertGreater(active["s1_util_pct"], 0.0)

        cell.update_plc_state(plc_state(run=False, powered=True))
        idle = cell.step(60.0)
        self.assertEqual(idle["s1_util_pct"], 0.0)

    def test_station_two_type_changeover_is_four_seconds_and_freezes(self):
        cell = LiveCellSimulator(order=["A", "B"], time_scale=1)
        cell.update_plc_state(plc_state())

        for _ in range(2500):
            snapshot = cell.step(0.05)
            if snapshot["s2_in_changeover"]:
                break
        self.assertTrue(snapshot["s2_in_changeover"])
        self.assertEqual(snapshot["changeovers"], 1)
        # The changeover starts at the opening edge of the tick in which it is
        # observed; that first 50 ms slice has already elapsed in this snapshot.
        self.assertAlmostEqual(snapshot["changeover_remaining_s"], 3.95)

        cell.update_plc_state(plc_state(run=False, powered=True))
        frozen = cell.step(1.0)
        self.assertTrue(frozen["s2_in_changeover"])
        self.assertAlmostEqual(frozen["changeover_remaining_s"], 3.95)

        cell.update_plc_state(plc_state())
        after = cell.step(1.25)
        self.assertAlmostEqual(after["changeover_remaining_s"], 2.70)
        after = cell.step(2.8)
        self.assertFalse(after["s2_in_changeover"])
        self.assertGreater(after["stations"]["s2"]["progress"], 0.0)

    def test_time_scale_noise_and_order_reset(self):
        default_cell = LiveCellSimulator(order=["A"])
        self.assertEqual(default_cell.time_scale, 10)

        cell = LiveCellSimulator(order=["A", "B", "C"], time_scale=5)
        cell.update_plc_state(plc_state())
        snapshot = cell.step(0.05)
        self.assertAlmostEqual(snapshot["sim_elapsed_s"], 0.25)
        self.assertEqual(snapshot["time_scale"], 5)

        cell.set_noise(True)
        self.assertTrue(cell.snapshot()["noise"])
        cell.set_noise(False)
        self.assertFalse(cell.snapshot()["noise"])

        cell.set_time_scale(20)
        self.assertEqual(cell.step(0.05)["time_scale"], 20)
        with self.assertRaises(ValueError):
            cell.set_time_scale(2)

        cell.reset_order(sequence=["A", "B", "C"], strategy="SPT")
        self.assertEqual(cell.snapshot()["active_strategy"], "SPT")
        cell.update_plc_state(plc_state(run=False, powered=False))
        reset = cell.snapshot()
        self.assertEqual(reset["completed_parts"], 0)
        self.assertEqual(reset["total_parts"], 3)
        self.assertEqual(reset["parts"], [])
        self.assertEqual(reset["energy_kwh"], 0.0)


class TestSCADABackend(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            cls.modbus_port = probe.getsockname()[1]
        env = os.environ.copy()
        env["THINKFORGE_MODBUS_PORT"] = str(cls.modbus_port)
        cls.mock = subprocess.Popen(
            [sys.executable, str(ROOT_DIR / "bridge" / "mock_plc.py")],
            cwd=ROOT_DIR,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        cls._wait_socket(cls.modbus_port)
        cls.db_path = Path(cls.temp_dir.name) / "scada-test.db"
        cls.app = create_app(
            mode="mock",
            modbus_port=cls.modbus_port,
            db_path=cls.db_path,
            order=["A"],
        )
        from starlette.testclient import TestClient

        cls.client_context = TestClient(cls.app)
        cls.client = cls.client_context.__enter__()
        cls.service = cls.app.state.service
        cls._wait_connected(cls.service)

    @classmethod
    def tearDownClass(cls):
        cls.client_context.__exit__(None, None, None)
        if cls.mock.poll() is None:
            cls.mock.terminate()
            try:
                cls.mock.wait(timeout=3)
            except subprocess.TimeoutExpired:
                cls.mock.kill()
                cls.mock.wait(timeout=3)
        cls.temp_dir.cleanup()

    @staticmethod
    def _wait_socket(port: int, timeout_s: float = 5.0):
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                    return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError(f"Mock PLC did not open Modbus port {port}")

    @staticmethod
    def _wait_connected(service, timeout_s: float = 5.0):
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if service.snapshot()["plc_connected"]:
                return
            time.sleep(0.05)
        raise RuntimeError("SCADA poller did not connect to the Mock PLC")

    def setUp(self):
        # Return the PLC to a safe stopped baseline between tests. Leave the
        # reset low for multiple 50 ms mock scan cycles before speed commands.
        self.service.plc.write_coil("System_Start", False)
        self.service.plc.write_coil("Fault_S2", False)
        self.service.plc.write_coil("E_Stop", False)
        time.sleep(0.12)
        self.service.plc.propose_ai_speed(350)
        self._wait_connected(self.service)

    def _wait_state(self, predicate, timeout_s: float = 3.0):
        deadline = time.monotonic() + timeout_s
        last = {}
        while time.monotonic() < deadline:
            last = self.service.plc.read_all_state()
            if predicate(last):
                return last
            time.sleep(0.05)
        self.fail(f"PLC did not reach expected state; last={last}")

    def test_root_health_and_experiments_routes(self):
        root = self.client.get("/")
        self.assertEqual(root.status_code, 200)
        self.assertTrue(root.headers["content-type"].startswith("text/html"))
        self.assertIn("<title>ThinkForge | Industrial Digital Twin SCADA</title>", root.text)

        css = self.client.get("/static/styles.css")
        self.assertEqual(css.status_code, 200)
        self.assertTrue(css.headers["content-type"].startswith("text/css"))
        self.assertIn("#0d1117", css.text)

        app_module = self.client.get("/static/app.js")
        self.assertEqual(app_module.status_code, 200)
        self.assertTrue(app_module.headers["content-type"].startswith(("application/javascript", "text/javascript")))
        self.assertIn('"/ws/live"', self.client.get("/static/websocket.js").text)

        # Phase D launcher checks these browser-facing root asset URLs too;
        # retain the original /static/* paths used by the dashboard HTML.
        for path, media_type in (
            ("/styles.css", "text/css"),
            ("/app.js", ("application/javascript", "text/javascript")),
            ("/factory_canvas.js", ("application/javascript", "text/javascript")),
            ("/api.js", ("application/javascript", "text/javascript")),
        ):
            asset = self.client.get(path)
            self.assertEqual(asset.status_code, 200, path)
            self.assertTrue(asset.headers["content-type"].startswith(media_type), path)

        health = self.client.get("/api/health")
        self.assertEqual(health.status_code, 200)
        self.assertTrue(health.json()["plc_connected"])
        self.assertEqual(health.json()["modbus_connection"]["port"], self.modbus_port)

        experiments = self.client.get("/api/experiments")
        self.assertEqual(experiments.status_code, 200)
        self.assertEqual(set(experiments.json()["experiments"]), {"exp1", "exp2", "exp3", "exp4", "exp5"})
        plot = self.client.get("/results/plot_twin_validation.png")
        self.assertEqual(plot.status_code, 200)
        self.assertEqual(plot.headers["content-type"], "image/png")
        self.assertEqual(self.client.get("/results/../summary.md").status_code, 404)

    def test_plc_start_stop_and_start_interlock(self):
        started = self.client.post("/api/plc/start")
        self.assertEqual(started.status_code, 200, started.text)
        self._wait_state(lambda state: state["conveyor_run"])

        self.client.post("/api/plc/fault-s2", json={"active": True})
        halted = self._wait_state(lambda state: state["fault_s2"] and not state["conveyor_run"])
        self.assertFalse(halted["conveyor_run"])
        blocked = self.client.post("/api/plc/start")
        self.assertEqual(blocked.status_code, 409)

        self.client.post("/api/plc/fault-s2", json={"active": False})
        self.client.post("/api/plc/stop")
        time.sleep(0.12)
        self.assertFalse(self.service.plc.read_all_state()["conveyor_run"])
        restarted = self.client.post("/api/plc/start")
        self.assertEqual(restarted.status_code, 200)
        self._wait_state(lambda state: state["conveyor_run"])
        stopped = self.client.post("/api/plc/stop")
        self.assertEqual(stopped.status_code, 200)
        self._wait_state(lambda state: not state["conveyor_run"])

    def test_valid_and_unsafe_speed_proposals_preserve_active_speed(self):
        valid = self.client.post("/api/plc/speed", json={"speed_mm_s": 250})
        self.assertEqual(valid.status_code, 200, valid.text)
        self.assertTrue(valid.json()["accepted"])
        self.assertEqual(valid.json()["active_speed_mm_s"], 250)

        unsafe = self.client.post("/api/plc/speed", json={"speed_mm_s": 900})
        self.assertEqual(unsafe.status_code, 200, unsafe.text)
        self.assertTrue(unsafe.json()["rejected"])
        self.assertEqual(unsafe.json()["active_speed_mm_s"], 250)

    def test_estop_halts_and_clearing_does_not_restart(self):
        self.client.post("/api/plc/start")
        self._wait_state(lambda state: state["conveyor_run"])
        active = self.client.post("/api/plc/estop", json={"active": True})
        self.assertEqual(active.status_code, 200)
        self.assertEqual(self.client.post("/api/plc/start").status_code, 409)
        halted = self._wait_state(lambda state: state["e_stop"] and not state["conveyor_run"])
        self.assertFalse(halted["system_start"])

        cleared = self.client.post("/api/plc/estop", json={"active": False})
        self.assertEqual(cleared.status_code, 200)
        state = self._wait_state(lambda state: not state["e_stop"] and not state["system_start"])
        self.assertFalse(state["conveyor_run"])

    def test_optimizer_runs_and_logs_actual_result(self):
        before = get_optimizer_runs(limit=10, db_path=self.db_path)
        methods = {
            "fifo": "FIFO (Baseline)",
            "spt": "SPT (Heuristic)",
            "ortools": "OR-Tools CP-SAT",
            "ga": "DEAP Genetic Algorithm",
        }
        for method, expected_strategy in methods.items():
            result = self.client.post(
                "/api/optimizer/run",
                json={"method": method, "fault_s2": False, "apply_to_plc": False},
            )
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()["result"]["strategy"], expected_strategy)
            self.assertIsNone(result.json()["applied_to_plc"])
        after = get_optimizer_runs(limit=10, db_path=self.db_path)
        self.assertEqual(len(after), len(before) + len(methods))
        self.assertEqual(after[0]["strategy"], "DEAP Genetic Algorithm")

        applied = self.client.post(
            "/api/optimizer/run",
            json={"method": "fifo", "fault_s2": False, "apply_to_plc": True},
        )
        self.assertEqual(applied.status_code, 200, applied.text)
        self.assertTrue(applied.json()["applied_to_plc"]["accepted"])

    def test_cell_control_time_scale_noise_and_batch_reset(self):
        changed = self.client.post(
            "/api/cell/control", json={"time_scale": 20, "noise": True}
        )
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(changed.json()["cell"]["time_scale"], 20)
        self.assertTrue(changed.json()["cell"]["noise"])

        reset = self.client.post(
            "/api/cell/control",
            json={"reset_batch": True, "sequence": ["A"], "strategy": "FIFO"},
        )
        self.assertEqual(reset.status_code, 200, reset.text)
        self.assertEqual(reset.json()["cell"]["total_parts"], 1)
        self.assertEqual(reset.json()["cell"]["parts"], [])
        self.client.post("/api/cell/control", json={"noise": False, "time_scale": 10})

    def test_production_pulse_queue_deduplicates_completion(self):
        before = self.service.plc.read_all_state()["production_count"]
        completed = {"part_id": 91}
        self.service.enqueue_part_exit(completed)
        self.service.enqueue_part_exit(completed)
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            count = self.service.plc.read_all_state()["production_count"]
            if count >= before + 1:
                break
            time.sleep(0.05)
        self.assertEqual(count, before + 1)
        self.service._pulse_queue.join()

    def test_websocket_frame_structure(self):
        with self.client.websocket_connect("/ws/live") as websocket:
            frame = websocket.receive_json()
        self.assertEqual(set(frame), {"plc", "cell", "history", "events"})
        self.assertTrue(frame["plc"]["plc_connected"])
        self.assertIn("Part_Exit_Pulse", frame["plc"]["coils"])
        self.assertIn("Active_Speed", frame["plc"]["holding_registers"])
        self.assertIn("parts", frame["cell"])
        self.assertIn("stations", frame["cell"])
        self.assertLessEqual(len(frame["history"]), 120)
        self.assertLessEqual(len(frame["events"]), 30)

    def test_exp4_runs_six_steps_against_mock_plc(self):
        response = self.client.post("/api/exp4/run")
        self.assertEqual(response.status_code, 202, response.text)
        run_id = response.json()["experiment"]["run_id"]
        deadline = time.monotonic() + 15.0
        status = self.service.experiment_status()
        while time.monotonic() < deadline and status["running"]:
            time.sleep(0.05)
            status = self.service.experiment_status()
        self.assertEqual(status["run_id"], run_id)
        self.assertEqual(status["status"], "passed", status["message"])
        self.assertEqual(len(status["steps"]), 6)
        final = self.service.plc.read_all_state()
        self.assertFalse(final["system_start"])
        self.assertFalse(final["conveyor_run"])

    def test_concurrent_polling_and_commands_are_serialized(self):
        errors = []

        def operation(index):
            try:
                if index % 2:
                    self.service.plc.read_all_state()
                else:
                    self.service.plc.write_coil("System_Start", False)
            except Exception as exc:  # surface worker errors in the unittest thread
                errors.append(exc)

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(operation, range(40)))
        self.assertEqual(errors, [])
        self.assertTrue(self.service.snapshot()["plc_connected"])


class TestSCADADisconnectAndShutdown(unittest.TestCase):
    def test_disconnected_plc_is_recorded_and_shutdown_stops_workers(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                disconnected_port = probe.getsockname()[1]
            db_path = Path(temp_dir) / "offline.db"
            app = create_app(
                mode="mock",
                modbus_port=disconnected_port,
                db_path=db_path,
                order=["A"],
            )
            from starlette.testclient import TestClient

            service = app.state.service
            with TestClient(app) as client:
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline:
                    rows = get_latest_telemetry(db_path=db_path)
                    if rows is not None:
                        break
                    time.sleep(0.05)
                self.assertIsNotNone(rows)
                self.assertEqual(rows["plc_connected"], 0)
                self.assertEqual(client.get("/api/health").status_code, 200)
                self.assertFalse(client.get("/api/health").json()["plc_connected"])
            self.assertTrue(service.plc.closed)
            self.assertFalse(service._poll_thread.is_alive())
            self.assertFalse(service._pulse_thread.is_alive())
            self.assertTrue(
                service.cell._thread is None or not service.cell._thread.is_alive()
            )


if __name__ == "__main__":
    unittest.main()
