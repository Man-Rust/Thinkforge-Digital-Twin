"""Starlette SCADA gateway for the ThinkForge live cell and PLC.

Run with ``python -m scada.server --mode mock`` after starting the existing
Mock PLC, or use ``--mode openplc`` for the frozen OpenPLC endpoint.  The
gateway owns its single PLC poller; do not start ``bridge/plc_bridge.py`` beside
this application.
"""
from __future__ import annotations

import argparse
import asyncio
import csv
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import queue
import threading
import time
from typing import Any, Callable
import uuid

import anyio
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse
from starlette.routing import Mount, Route, WebSocketRoute
from starlette.staticfiles import StaticFiles
from starlette.websockets import WebSocket, WebSocketDisconnect

from bridge.plc_bridge import PLCBridge
from data.db import (
    DEFAULT_DB_PATH,
    get_recent_events,
    get_telemetry_history,
    init_db,
    log_event,
    log_optimizer_run,
    log_telemetry,
)
from optimizer import run_optimizer
from optimizer.baselines import run_fifo, run_spt
from sim.factory import PROCESS_TIMES, load_order
from sim.live_cell import LiveCellSimulator

LOGGER = logging.getLogger(__name__)
ROOT_DIR = Path(__file__).resolve().parents[1]
CONTRACT_PATH = ROOT_DIR / "config" / "contract.json"
RESULTS_DIR = ROOT_DIR / "experiments" / "results"
STATIC_DIR = Path(__file__).resolve().parent / "static"
POLL_INTERVAL_S = 0.25
WEBSOCKET_INTERVAL_S = 0.1
PART_EXIT_HOLD_S = 0.08
CONTRACT = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
MODBUS_DEFAULTS = CONTRACT["modbus"]


class SynchronizedPLC:
    """Single PLCBridge instance serialized across polling and all commands."""

    def __init__(
        self,
        host: str = str(MODBUS_DEFAULTS["host"]),
        port: int = int(MODBUS_DEFAULTS["port"]),
        bridge_factory: Callable[..., PLCBridge] = PLCBridge,
    ) -> None:
        self._lock = threading.RLock()
        self.bridge = bridge_factory(host=host, port=port)
        # A lost PLC should be detected promptly so the single poller can mark
        # it offline and try again at the next 250 ms interval.
        if getattr(self.bridge, "client", None) is not None:
            self.bridge.client.timeout = 0.25
        self.closed = False

    @property
    def lock(self) -> threading.RLock:
        return self._lock

    def read_all_state(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_open()
            state = self.bridge.read_all_state()
            state["part_exit_pulse"] = self.bridge.read_coil("Part_Exit_Pulse")
            return state

    def start_if_safe(self) -> None:
        with self._lock:
            self._ensure_open()
            state = self.bridge.read_all_state()
            if state["e_stop"] or state["fault_s2"]:
                raise SafetyInterlockError(
                    "Cannot start while E-stop or Fault_S2 is active; clear faults and follow PLC reset procedure."
                )
            self.bridge.write_coil("System_Start", True)

    def write_coil(self, name: str, value: bool) -> None:
        with self._lock:
            self._ensure_open()
            self.bridge.write_coil(name, value)

    def propose_ai_speed(self, speed_mm_s: int) -> dict[str, Any]:
        # PLCBridge writes the proposal register first and then applies it.
        with self._lock:
            self._ensure_open()
            return self.bridge.propose_ai_speed(speed_mm_s)

    def pulse_part_exit(self, hold_s: float = PART_EXIT_HOLD_S) -> None:
        # Hold the shared lock across the full high/low pulse so no other
        # Modbus read/write can collide with it. PLCBridge owns the edge timing.
        with self._lock:
            self._ensure_open()
            self.bridge.pulse_part_exit(hold_s=hold_s)

    def close(self) -> None:
        with self._lock:
            if not self.closed:
                self.bridge.close()
                self.closed = True

    def _ensure_open(self) -> None:
        if self.closed:
            raise ConnectionError("PLC controller is closed")


class SafetyInterlockError(RuntimeError):
    """A requested start conflicts with an active PLC safety input."""


class SCADAService:
    """Owns the gateway's poller, live cell, pulse worker and experiment task."""

    def __init__(
        self,
        mode: str = "openplc",
        host: str | None = None,
        modbus_port: int | None = None,
        db_path: Path | str = DEFAULT_DB_PATH,
        bridge_factory: Callable[..., PLCBridge] = PLCBridge,
        poll_interval_s: float = POLL_INTERVAL_S,
        optimizer_func: Callable[..., dict[str, Any]] = run_optimizer,
        order: list[str] | None = None,
    ) -> None:
        if mode not in {"mock", "openplc"}:
            raise ValueError("mode must be 'mock' or 'openplc'")
        self.mode = mode
        self.host = host or str(MODBUS_DEFAULTS["host"])
        self.modbus_port = int(modbus_port or MODBUS_DEFAULTS["port"])
        self.db_path = Path(db_path)
        self.poll_interval_s = max(0.02, float(poll_interval_s))
        self.optimizer_func = optimizer_func
        self.order = list(load_order() if order is None else order)
        self.plc = SynchronizedPLC(
            host=self.host, port=self.modbus_port, bridge_factory=bridge_factory
        )
        self.cell = LiveCellSimulator(order=self.order, on_part_complete=self.enqueue_part_exit)
        self.stop_event = threading.Event()
        self.snapshot_lock = threading.RLock()
        self._state: dict[str, Any] = {
            "plc_connected": False,
            "system_start": False,
            "conveyor_run": False,
            "ai_apply_cmd": False,
            "ai_speed_rejected": False,
            "e_stop": False,
            "fault_s2": False,
            "active_speed_mm_s": int(CONTRACT["safety_limits_mm_s"]["default_speed"]),
            "proposed_speed_mm_s": int(CONTRACT["safety_limits_mm_s"]["default_speed"]),
            "production_count": 0,
            "last_good_ts": None,
            "state_age_s": None,
        }
        self._last_connected_state: dict[str, Any] | None = None
        self._last_good_monotonic: float | None = None
        self._poll_thread: threading.Thread | None = None
        self._pulse_queue: queue.Queue[tuple[int, int] | None] = queue.Queue()
        self._batch_generation = 0
        self._pulse_keys: set[tuple[int, int]] = set()
        self._pulse_keys_lock = threading.Lock()
        self._pulse_thread: threading.Thread | None = None
        self._experiment_lock = threading.Lock()
        self._experiment_thread: threading.Thread | None = None
        self._experiment: dict[str, Any] = {
            "running": False,
            "run_id": None,
            "step": 0,
            "step_name": None,
            "status": "idle",
            "message": "No safety proof run in this session.",
            "steps": [],
        }
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        init_db(self.db_path)
        self.stop_event.clear()
        self._started = True
        self._pulse_thread = threading.Thread(
            target=self._pulse_worker, name="scada-part-exit-pulses", daemon=True
        )
        self._poll_thread = threading.Thread(
            target=self._poll_loop, name="scada-plc-poller", daemon=True
        )
        self._pulse_thread.start()
        self._poll_thread.start()
        self.cell.start()

    def stop(self, timeout_s: float = 3.0) -> None:
        if not self._started:
            self.plc.close()
            return
        self.stop_event.set()
        self.cell.stop(timeout=timeout_s)
        poll_thread = self._poll_thread
        if poll_thread is not None:
            poll_thread.join(timeout=timeout_s)
        experiment_thread = self._experiment_thread
        if experiment_thread is not None and experiment_thread.is_alive():
            experiment_thread.join(timeout=timeout_s)
        # Do not send a backlog of finished-part pulses after the server has
        # been asked to stop. Record and discard only requests not yet started.
        dropped = 0
        while True:
            try:
                item = self._pulse_queue.get_nowait()
            except queue.Empty:
                break
            else:
                if item is not None:
                    dropped += 1
                self._pulse_queue.task_done()
        if dropped:
            try:
                log_event(
                    "PART_EXIT_PULSE_DROPPED_SHUTDOWN",
                    f"Dropped {dropped} queued completion pulse(s) during SCADA shutdown.",
                    severity="WARNING",
                    db_path=self.db_path,
                )
            except Exception:
                LOGGER.exception("Could not log shutdown pulse drops")
        self._pulse_queue.put(None)
        pulse_thread = self._pulse_thread
        if pulse_thread is not None:
            pulse_thread.join(timeout=timeout_s)
        self.plc.close()
        self._started = False

    def snapshot(self) -> dict[str, Any]:
        with self.snapshot_lock:
            state = dict(self._state)
            if self._last_good_monotonic is not None:
                state["state_age_s"] = max(
                    0.0, time.monotonic() - self._last_good_monotonic
                )
            return state

    def _poll_loop(self) -> None:
        previous_connected = False
        while not self.stop_event.is_set():
            started = time.monotonic()
            try:
                current = self.plc.read_all_state()
            except Exception as exc:
                LOGGER.warning("PLC poll failed; retrying: %s", exc)
                now_utc = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
                with self.snapshot_lock:
                    old = dict(self._state)
                    # Preserve only last observed register/input values and mark
                    # them explicitly stale; force the live twin to fail closed.
                    offline = dict(self._last_connected_state or old)
                    offline["plc_connected"] = False
                    offline["last_good_ts"] = old.get("last_good_ts")
                    offline["state_age_s"] = (
                        max(0.0, time.monotonic() - self._last_good_monotonic)
                        if self._last_good_monotonic is not None
                        else None
                    )
                    self._state = offline
                self.cell.update_plc_state({"plc_connected": False})
                try:
                    log_telemetry(offline, db_path=self.db_path)
                except Exception:
                    LOGGER.exception("Could not record disconnected PLC telemetry")
                if previous_connected:
                    try:
                        log_event(
                            "PLC_COMM_LOST",
                            f"PLC disconnected at {now_utc}; last successful state is marked stale. {exc}",
                            severity="ERROR",
                            active_speed_mm_s=offline.get("active_speed_mm_s"),
                            production_count=offline.get("production_count"),
                            db_path=self.db_path,
                        )
                    except Exception:
                        LOGGER.exception("Could not record PLC disconnect event")
                previous_connected = False
            else:
                current["plc_connected"] = True
                now_utc = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
                with self.snapshot_lock:
                    previous_snapshot = dict(self._state)
                    current["last_good_ts"] = now_utc
                    current["state_age_s"] = 0.0
                    self._state = current
                    self._last_connected_state = dict(current)
                    self._last_good_monotonic = time.monotonic()
                self.cell.update_plc_state(current)
                try:
                    log_telemetry(current, db_path=self.db_path)
                except Exception:
                    # A historian outage must not be reported as PLC loss.
                    LOGGER.exception("Could not record connected PLC telemetry")
                self._log_transitions(
                    previous_snapshot, current, reconnected=not previous_connected
                )
                previous_connected = True
            wait_s = max(0.0, self.poll_interval_s - (time.monotonic() - started))
            self.stop_event.wait(wait_s)

    def _log_transitions(
        self,
        previous: dict[str, Any],
        current: dict[str, Any],
        *,
        reconnected: bool,
    ) -> None:
        try:
            if reconnected:
                event_type = "PLC_RECONNECTED" if previous.get("last_good_ts") else "PLC_CONNECTED"
                log_event(
                    event_type,
                    f"Connected to PLC at {self.host}:{self.modbus_port}",
                    active_speed_mm_s=current["active_speed_mm_s"],
                    production_count=current["production_count"],
                    db_path=self.db_path,
                )
            elif previous.get("plc_connected"):
                for key, event_name, true_details, false_details, severity in (
                    ("system_start", "SYSTEM", "System started", "System stopped", "INFO"),
                    ("conveyor_run", "CONVEYOR", "Conveyor started", "Conveyor stopped", "INFO"),
                    ("e_stop", "E_STOP", "E-stop activated", "E-stop cleared", "CRITICAL"),
                    ("fault_s2", "FAULT_S2", "Station 2 fault active", "Station 2 fault cleared", "WARNING"),
                    ("ai_speed_rejected", "AI_SPEED_REJECTED", "AI speed rejected", "AI speed rejection cleared", "WARNING"),
                ):
                    if bool(previous.get(key)) != bool(current.get(key)):
                        active = bool(current.get(key))
                        log_event(
                            event_name,
                            true_details if active else false_details,
                            severity=severity if active else "INFO",
                            active_speed_mm_s=current["active_speed_mm_s"],
                            production_count=current["production_count"],
                            db_path=self.db_path,
                        )
                if previous.get("active_speed_mm_s") != current.get("active_speed_mm_s"):
                    log_event(
                        "AI_SPEED_APPLIED",
                        f"Active speed changed {previous.get('active_speed_mm_s')} → {current.get('active_speed_mm_s')} mm/s",
                        active_speed_mm_s=current["active_speed_mm_s"],
                        production_count=current["production_count"],
                        db_path=self.db_path,
                    )
                if current["production_count"] > previous.get("production_count", 0):
                    delta = current["production_count"] - previous.get("production_count", 0)
                    log_event(
                        "PART_COMPLETED",
                        f"+{delta} part(s) counted by PLC; total={current['production_count']}",
                        active_speed_mm_s=current["active_speed_mm_s"],
                        production_count=current["production_count"],
                        db_path=self.db_path,
                    )
        except Exception:
            LOGGER.exception("Could not record PLC state transition")

    def enqueue_part_exit(self, completed: dict[str, Any]) -> None:
        part_id = int(completed["part_id"])
        with self._pulse_keys_lock:
            key = (self._batch_generation, part_id)
            if key in self._pulse_keys:
                return
            self._pulse_keys.add(key)
        self._pulse_queue.put_nowait(key)

    def _pulse_worker(self) -> None:
        while True:
            key = self._pulse_queue.get()
            try:
                if key is None:
                    return
                generation, part_id = key
                try:
                    self.plc.pulse_part_exit()
                    log_event(
                        "PART_EXIT_PULSE_SENT",
                        f"Part {part_id} completion pulse sent for batch {generation}",
                        db_path=self.db_path,
                    )
                except Exception as exc:
                    LOGGER.warning("Part exit pulse failed for part %s: %s", part_id, exc)
                    try:
                        log_event(
                            "PART_EXIT_PULSE_FAILED",
                            f"Part {part_id} pulse failed for batch {generation}: {exc}",
                            severity="ERROR",
                            db_path=self.db_path,
                        )
                    except Exception:
                        LOGGER.exception("Could not log failed part pulse")
            finally:
                self._pulse_queue.task_done()

    def reset_batch(self, sequence: list[str] | None = None, strategy: str = "FIFO") -> None:
        selected = list(load_order() if sequence is None else sequence)
        if sequence is None and str(strategy).upper() == "SPT":
            selected = [
                part_type
                for _, part_type in sorted(
                    enumerate(selected),
                    key=lambda item: (sum(PROCESS_TIMES[item[1]]), item[0]),
                )
            ]
        with self.snapshot_lock:
            self.cell.reset_order(sequence=sequence, strategy=strategy)
            self.order = selected
        with self._pulse_keys_lock:
            self._batch_generation += 1
            self._pulse_keys.clear()
        log_event(
            "CELL_BATCH_RESET",
            f"Live batch reset; strategy={strategy}; parts={len(self.order)}",
            db_path=self.db_path,
        )

    def run_optimizer(self, method: str, fault_s2: bool) -> dict[str, Any]:
        with self.snapshot_lock:
            order = list(self.order)
        fault_window = (2000.0, 2600.0) if fault_s2 else None
        if method == "fifo":
            fifo = run_fifo(order, fault_s2_window=fault_window)
            optimized = fifo
            result = {
                "fifo": fifo["metrics"],
                "optimized": optimized["metrics"],
                "best_speed_mm_s": round(
                    optimized["metrics"]["conveyor_speed_m_s"] * 1000
                ),
                "cost_j": optimized["cost_j"],
                "strategy": "FIFO (Baseline)",
                "sequence": optimized["sequence"],
            }
        elif method == "spt":
            fifo = run_fifo(order, fault_s2_window=fault_window)
            optimized = run_spt(order, fifo_ref=fifo["metrics"], fault_s2_window=fault_window)
            result = {
                "fifo": fifo["metrics"],
                "optimized": optimized["metrics"],
                "best_speed_mm_s": round(
                    optimized["metrics"]["conveyor_speed_m_s"] * 1000
                ),
                "cost_j": optimized["cost_j"],
                "strategy": optimized["strategy"],
                "sequence": optimized["sequence"],
            }
        else:
            result = self.optimizer_func(
                order, method=method, fault_s2_window=fault_window
            )
        log_optimizer_run(result, db_path=self.db_path)
        return result

    def apply_optimizer_result(self, result: dict[str, Any]) -> dict[str, Any]:
        speed = int(result["best_speed_mm_s"])
        if not 0 <= speed <= 65535:
            raise ValueError("Optimizer returned a value outside the Modbus register range")
        plc_result = self.plc.propose_ai_speed(speed)
        if plc_result["accepted"]:
            self.reset_batch(
                sequence=list(result.get("sequence") or self.order),
                strategy=str(result.get("strategy", "Optimized")),
            )
        return plc_result

    def start_exp4(self) -> dict[str, Any]:
        with self._experiment_lock:
            if self._experiment.get("running"):
                raise RuntimeError("Experiment 4 is already running")
            run_id = str(uuid.uuid4())
            self._experiment = {
                "running": True,
                "run_id": run_id,
                "step": 0,
                "step_name": "Preparing PLC",
                "status": "running",
                "message": "Safety proof sequence started.",
                "steps": [],
            }
            self._experiment_thread = threading.Thread(
                target=self._run_exp4,
                args=(run_id,),
                name="scada-exp4-safety-proof",
                daemon=True,
            )
            self._experiment_thread.start()
            return dict(self._experiment)

    def _exp4_step(self, run_id: str, step: int, name: str, message: str) -> None:
        item = {
            "step": step,
            "name": name,
            "status": "passed",
            "message": message,
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        }
        with self._experiment_lock:
            if self._experiment.get("run_id") != run_id:
                return
            self._experiment["step"] = step
            self._experiment["step_name"] = name
            self._experiment["message"] = message
            self._experiment["steps"].append(item)
        log_event(
            "EXP4_STEP_PASSED",
            f"Step {step}: {name} — {message}",
            db_path=self.db_path,
        )

    def _wait_for_plc(self, predicate: Callable[[dict[str, Any]], bool], timeout_s: float = 3.0) -> dict[str, Any]:
        deadline = time.monotonic() + timeout_s
        last: dict[str, Any] = {}
        while time.monotonic() < deadline and not self.stop_event.is_set():
            last = self.plc.read_all_state()
            if predicate(last):
                return last
            time.sleep(0.05)
        raise TimeoutError(f"PLC did not reach expected state; last={last}")

    def _run_exp4(self, run_id: str) -> None:
        completed = False
        try:
            if not self.snapshot().get("plc_connected"):
                raise ConnectionError("Experiment 4 requires a connected PLC")
            # Clear test inputs, take Start low for a full 50 ms scan, then make
            # an intentional start request. The PLC's latch logic remains owner.
            current = self.plc.read_all_state()
            if current["e_stop"]:
                self.plc.write_coil("E_Stop", False)
            if current["fault_s2"]:
                self.plc.write_coil("Fault_S2", False)
            self.plc.write_coil("System_Start", False)
            time.sleep(0.12)
            self.plc.write_coil("System_Start", True)
            self._wait_for_plc(lambda state: state["conveyor_run"])
            self._exp4_step(run_id, 1, "Start line", "PLC reports Conveyor_Run=True.")

            valid = self.plc.propose_ai_speed(250)
            if not valid["accepted"] or valid["active_speed_mm_s"] != 250:
                raise AssertionError(f"Valid 250 mm/s proposal was not accepted: {valid}")
            self._exp4_step(run_id, 2, "Valid speed", "250 mm/s accepted by the PLC.")

            unsafe = self.plc.propose_ai_speed(900)
            if not unsafe["rejected"] or unsafe["active_speed_mm_s"] != 250:
                raise AssertionError(f"PLC did not reject 900 mm/s and retain 250: {unsafe}")
            self._exp4_step(run_id, 3, "Unsafe speed", "900 mm/s rejected; active speed stayed at 250 mm/s.")

            self.plc.write_coil("Fault_S2", True)
            self._wait_for_plc(lambda state: not state["conveyor_run"] and state["fault_s2"])
            self._exp4_step(run_id, 4, "Station 2 fault", "Fault_S2 halted the PLC conveyor.")

            self.plc.write_coil("Fault_S2", False)
            self.plc.write_coil("System_Start", False)
            time.sleep(0.12)
            self.plc.write_coil("System_Start", True)
            self._wait_for_plc(lambda state: state["conveyor_run"] and not state["fault_s2"])
            self._exp4_step(run_id, 5, "Recovery", "Fault cleared; Start was reset low for PLC scans before deliberate restart.")

            self.plc.write_coil("E_Stop", True)
            self._wait_for_plc(lambda state: not state["conveyor_run"] and state["e_stop"])
            self.plc.write_coil("System_Start", False)
            self.plc.write_coil("E_Stop", False)
            self._wait_for_plc(lambda state: not state["e_stop"] and not state["system_start"])
            self._exp4_step(run_id, 6, "E-stop", "E-stop halted the line; it was cleared with Start low, leaving restart deliberate.")
            completed = True
        except Exception as exc:
            LOGGER.exception("Experiment 4 proof failed")
            log_event("EXP4_FAILED", str(exc), severity="ERROR", db_path=self.db_path)
            with self._experiment_lock:
                if self._experiment.get("run_id") == run_id:
                    self._experiment["status"] = "failed"
                    self._experiment["message"] = str(exc)
        finally:
            if not completed:
                # Fail safe: request Start low, but never clear an active fault
                # or E-stop in failure cleanup.
                try:
                    self.plc.write_coil("System_Start", False)
                except Exception:
                    pass
            with self._experiment_lock:
                if self._experiment.get("run_id") == run_id:
                    self._experiment["running"] = False
                    if completed:
                        self._experiment["status"] = "passed"
                        self._experiment["message"] = "All six PLC safety proof steps passed."

    def experiment_status(self) -> dict[str, Any]:
        with self._experiment_lock:
            return json.loads(json.dumps(self._experiment))

    def live_frame(self) -> dict[str, Any]:
        state = self.snapshot()
        plc_frame = {
            "plc_connected": state["plc_connected"],
            "state_age_s": state["state_age_s"],
            "last_good_ts": state["last_good_ts"],
            "backend_mode": self.mode,
            "coils": {
                "System_Start": state["system_start"],
                "Conveyor_Run": state["conveyor_run"],
                "AI_Apply_Cmd": state["ai_apply_cmd"],
                "AI_Speed_Rejected": state["ai_speed_rejected"],
                "E_Stop": state["e_stop"],
                "Fault_S2": state["fault_s2"],
                "Part_Exit_Pulse": state.get("part_exit_pulse", False),
            },
            "holding_registers": {
                "AI_Proposed_Speed": state["proposed_speed_mm_s"],
                "Active_Speed": state["active_speed_mm_s"],
                "Production_Count": state["production_count"],
            },
        }
        return {
            "plc": plc_frame,
            "cell": self.cell.snapshot(),
            "history": get_telemetry_history(limit=120, db_path=self.db_path),
            "events": get_recent_events(limit=30, db_path=self.db_path),
        }


def _service(request: Request) -> SCADAService:
    return request.app.state.service


async def _json_body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception:
        raise ValueError("Request body must be valid JSON.") from None
    if not isinstance(body, dict):
        raise ValueError("Request body must be a JSON object.")
    return body


def _error(message: str, status_code: int) -> JSONResponse:
    return JSONResponse({"ok": False, "error": message}, status_code=status_code)


async def root(_request: Request) -> FileResponse:
    """Serve the no-build SCADA interface from the same Python gateway."""
    return FileResponse(STATIC_DIR / "index.html", media_type="text/html")


async def api_health(request: Request) -> JSONResponse:
    service = _service(request)
    state = service.snapshot()
    return JSONResponse(
        {
            "ok": True,
            "service": "ThinkForge SCADA Gateway",
            "backend_mode": service.mode,
            "plc_connected": state["plc_connected"],
            "plc_state_age_s": state["state_age_s"],
            "modbus": CONTRACT["modbus"],
            "modbus_connection": {"host": service.host, "port": service.modbus_port},
            "safety_limits_mm_s": CONTRACT["safety_limits_mm_s"],
            "background": {
                "poller_alive": bool(service._poll_thread and service._poll_thread.is_alive()),
                "live_cell_alive": service.cell._thread is not None and service.cell._thread.is_alive(),
                "pulse_worker_alive": bool(service._pulse_thread and service._pulse_thread.is_alive()),
            },
        }
    )


async def api_telemetry_latest(request: Request) -> JSONResponse:
    """Read-only latest PLC + cell telemetry snapshot for remote LAN Webots clients."""
    service = _service(request)
    state = service.snapshot()
    coils = state.get("coils") or {}
    regs = state.get("registers") or {}
    age = state.get("state_age_s")
    connected = bool(state.get("plc_connected"))
    telemetry_fresh = connected and age is not None and float(age) <= 2.0
    cell_snap = service.cell.snapshot()
    return JSONResponse(
        {
            "ok": True,
            "telemetry": {
                "ts": state.get("ts") or state.get("updated_utc") or datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                "plc_connected": connected,
                "telemetry_fresh": telemetry_fresh,
                "state_age_s": age,
                "system_start": bool(coils.get("System_Start", state.get("system_start", False))),
                "conveyor_run": bool(coils.get("Conveyor_Run", state.get("conveyor_run", False))),
                "e_stop": bool(coils.get("E_Stop", state.get("e_stop", False))),
                "fault_s2": bool(coils.get("Fault_S2", state.get("fault_s2", False))),
                "ai_speed_rejected": bool(coils.get("AI_Speed_Rejected", state.get("ai_speed_rejected", False))),
                "active_speed_mm_s": int(regs.get("Active_Speed", state.get("active_speed_mm_s", 350))),
                "proposed_speed_mm_s": int(regs.get("AI_Proposed_Speed", state.get("proposed_speed_mm_s", 350))),
                "production_count": int(regs.get("Production_Count", state.get("production_count", 0))),
            },
            "cell": {
                "completed_parts": cell_snap.get("completed_parts", 0),
                "live_power_kw": cell_snap.get("live_power_kw", 0.0),
                "s2_in_changeover": bool(cell_snap.get("s2_in_changeover", False)),
                "active_strategy": cell_snap.get("active_strategy", "FIFO"),
            },
        }
    )


async def plc_start(request: Request) -> JSONResponse:
    service = _service(request)
    try:
        await anyio.to_thread.run_sync(service.plc.start_if_safe)
        return JSONResponse({"ok": True, "system_start_commanded": True})
    except SafetyInterlockError as exc:
        return _error(str(exc), 409)
    except Exception as exc:
        return _error(f"PLC start failed: {exc}", 503)


async def plc_stop(request: Request) -> JSONResponse:
    service = _service(request)
    try:
        await anyio.to_thread.run_sync(service.plc.write_coil, "System_Start", False)
        return JSONResponse({"ok": True, "system_start_commanded": False})
    except Exception as exc:
        return _error(f"PLC stop failed: {exc}", 503)


async def plc_estop(request: Request) -> JSONResponse:
    service = _service(request)
    try:
        body = await _json_body(request)
        if type(body.get("active")) is not bool:
            return _error("'active' must be true or false.", 400)
        active = body["active"]
        if active:
            await anyio.to_thread.run_sync(service.plc.write_coil, "E_Stop", True)
            await anyio.to_thread.run_sync(service.plc.write_coil, "System_Start", False)
        else:
            await anyio.to_thread.run_sync(service.plc.write_coil, "E_Stop", False)
        return JSONResponse({"ok": True, "e_stop_commanded": active, "restart_required": not active})
    except ValueError as exc:
        return _error(str(exc), 400)
    except Exception as exc:
        return _error(f"E-stop command failed: {exc}", 503)


async def plc_fault_s2(request: Request) -> JSONResponse:
    service = _service(request)
    try:
        body = await _json_body(request)
        if type(body.get("active")) is not bool:
            return _error("'active' must be true or false.", 400)
        await anyio.to_thread.run_sync(service.plc.write_coil, "Fault_S2", body["active"])
        return JSONResponse({"ok": True, "fault_s2_commanded": body["active"], "restart_required": not body["active"]})
    except ValueError as exc:
        return _error(str(exc), 400)
    except Exception as exc:
        return _error(f"Fault_S2 command failed: {exc}", 503)


async def plc_speed(request: Request) -> JSONResponse:
    service = _service(request)
    try:
        body = await _json_body(request)
        speed = body.get("speed_mm_s")
        if type(speed) is not int or not 0 <= speed <= 65535:
            return _error("'speed_mm_s' must be an integer in the Modbus range 0..65535.", 400)
        result = await anyio.to_thread.run_sync(service.plc.propose_ai_speed, speed)
        return JSONResponse({"ok": True, **result})
    except ValueError as exc:
        return _error(str(exc), 400)
    except Exception as exc:
        return _error(f"PLC speed proposal failed: {exc}", 503)


async def cell_control(request: Request) -> JSONResponse:
    service = _service(request)
    try:
        body = await _json_body(request)
        if "time_scale" in body:
            service.cell.set_time_scale(body["time_scale"])
        if "noise" in body:
            if type(body["noise"]) is not bool:
                return _error("'noise' must be true or false.", 400)
            service.cell.set_noise(body["noise"])
        if body.get("reset_batch") is True:
            sequence = body.get("sequence")
            strategy = body.get("strategy", "FIFO")
            if sequence is not None and (
                not isinstance(sequence, list)
                or any(not isinstance(part, str) for part in sequence)
            ):
                return _error("'sequence' must be a list of part-type strings.", 400)
            service.reset_batch(sequence=sequence, strategy=strategy)
        return JSONResponse({"ok": True, "cell": service.cell.snapshot()})
    except ValueError as exc:
        return _error(str(exc), 400)


async def optimizer_run(request: Request) -> JSONResponse:
    service = _service(request)
    try:
        body = await _json_body(request)
        method = body.get("method", "ga")
        if not isinstance(method, str) or method not in {"ga", "ortools", "spt", "fifo"}:
            return _error("'method' must be one of: ga, ortools, spt, fifo.", 400)
        fault_s2 = body.get("fault_s2", False)
        apply_to_plc = body.get("apply_to_plc", False)
        if type(fault_s2) is not bool or type(apply_to_plc) is not bool:
            return _error("'fault_s2' and 'apply_to_plc' must be true or false.", 400)
        result = await anyio.to_thread.run_sync(service.run_optimizer, method, fault_s2)
        applied = None
        if apply_to_plc:
            applied = await anyio.to_thread.run_sync(service.apply_optimizer_result, result)
        return JSONResponse({"ok": True, "result": result, "applied_to_plc": applied})
    except Exception as exc:
        return _error(f"Optimizer run failed: {exc}", 500)


async def exp4_run(request: Request) -> JSONResponse:
    service = _service(request)
    if not service.snapshot().get("plc_connected"):
        return _error("Experiment 4 requires a connected PLC.", 503)
    try:
        result = service.start_exp4()
        return JSONResponse({"ok": True, "experiment": result}, status_code=202)
    except RuntimeError as exc:
        return _error(str(exc), 409)


async def api_experiments(_request: Request) -> JSONResponse:
    names = {
        "exp1": ["exp1_baselines_raw.csv"],
        "exp2": ["exp2_twin_validation.csv"],
        "exp3": ["exp3_solver_benchmark.csv"],
        "exp4": ["exp4_safety_recovery_events.csv", "exp4_safety_recovery_telemetry.csv"],
        "exp5": ["exp5_demand_surge.csv"],
    }
    experiments: dict[str, Any] = {}
    for experiment, filenames in names.items():
        tables = {}
        for filename in filenames:
            path = RESULTS_DIR / filename
            if not path.is_file():
                continue
            with path.open("r", newline="", encoding="utf-8-sig") as file:
                reader = csv.DictReader(file)
                tables[filename] = {
                    "columns": reader.fieldnames or [],
                    "rows": list(reader),
                }
        experiments[experiment] = tables
    return JSONResponse({"ok": True, "experiments": experiments})


async def results_plot(request: Request) -> JSONResponse | FileResponse:
    filename = request.path_params["filename"]
    if not filename.startswith("plot_") or not filename.endswith(".png"):
        return _error("Only existing plot_*.png files are served here.", 404)
    root = RESULTS_DIR.resolve()
    path = (RESULTS_DIR / filename).resolve()
    if path.parent != root or not path.is_file():
        return _error("Plot not found.", 404)
    return FileResponse(path, media_type="image/png")


async def websocket_live(websocket: WebSocket) -> None:
    service: SCADAService = websocket.app.state.service
    await websocket.accept()
    try:
        while True:
            frame = await anyio.to_thread.run_sync(service.live_frame)
            await websocket.send_json(frame)
            await anyio.sleep(WEBSOCKET_INTERVAL_S)
    except WebSocketDisconnect:
        return
    except asyncio.CancelledError:
        raise
    except Exception:
        LOGGER.exception("Live WebSocket client disconnected after server error")
        try:
            await websocket.close(code=1011)
        except Exception:
            pass


def create_app(
    mode: str = "openplc",
    host: str | None = None,
    modbus_port: int | None = None,
    db_path: Path | str = DEFAULT_DB_PATH,
    bridge_factory: Callable[..., PLCBridge] = PLCBridge,
    poll_interval_s: float = POLL_INTERVAL_S,
    optimizer_func: Callable[..., dict[str, Any]] = run_optimizer,
    order: list[str] | None = None,
) -> Starlette:
    service = SCADAService(
        mode=mode,
        host=host,
        modbus_port=modbus_port,
        db_path=db_path,
        bridge_factory=bridge_factory,
        poll_interval_s=poll_interval_s,
        optimizer_func=optimizer_func,
        order=order,
    )

    @asynccontextmanager
    async def lifespan(_app: Starlette):
        service.start()
        try:
            yield
        finally:
            service.stop()

    routes = [
        Route("/", root, methods=["GET"]),
        Route("/api/health", api_health, methods=["GET"]),
        Route("/api/telemetry/latest", api_telemetry_latest, methods=["GET"]),
        Route("/api/plc/start", plc_start, methods=["POST"]),
        Route("/api/plc/stop", plc_stop, methods=["POST"]),
        Route("/api/plc/estop", plc_estop, methods=["POST"]),
        Route("/api/plc/fault-s2", plc_fault_s2, methods=["POST"]),
        Route("/api/plc/speed", plc_speed, methods=["POST"]),
        Route("/api/cell/control", cell_control, methods=["POST"]),
        Route("/api/optimizer/run", optimizer_run, methods=["POST"]),
        Route("/api/exp4/run", exp4_run, methods=["POST"]),
        Route("/api/experiments", api_experiments, methods=["GET"]),
        Route("/results/{filename:str}", results_plot, methods=["GET"]),
        WebSocketRoute("/ws/live", websocket_live),
        Mount("/static", app=StaticFiles(directory=STATIC_DIR), name="static"),
        # Keep the Phase C /static paths and also expose the explicitly
        # requested root asset URLs. Specific API routes above take precedence.
        Mount("/", app=StaticFiles(directory=STATIC_DIR), name="root-static"),
    ]
    app = Starlette(routes=routes, lifespan=lifespan)
    app.state.service = service
    return app


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="ThinkForge Industrial SCADA backend")
    parser.add_argument("--mode", choices=("mock", "openplc"), default="openplc")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--modbus-host", default=os.getenv("THINKFORGE_MODBUS_HOST", str(MODBUS_DEFAULTS["host"])))
    parser.add_argument("--modbus-port", type=int, default=int(os.getenv("THINKFORGE_MODBUS_PORT", MODBUS_DEFAULTS["port"])))
    parser.add_argument("--db-path", default=str(DEFAULT_DB_PATH))
    args = parser.parse_args()
    app = create_app(
        mode=args.mode,
        host=args.modbus_host,
        modbus_port=args.modbus_port,
        db_path=args.db_path,
    )
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()

