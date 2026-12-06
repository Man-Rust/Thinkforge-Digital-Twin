"""Deterministic 20 Hz live production cell, driven by PLC snapshots.

This is the real-time visualization twin.  The SimPy implementation in
``sim.factory`` remains the optimizer's fast-forward evaluation engine.
``step`` accepts wall-clock seconds and advances the virtual cell by the
configured playback scale; the optional runner calls it at 20 Hz.
"""
from __future__ import annotations

from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
import logging
import math
import random
import threading
import time
from typing import Any

from sim.factory import (
    CHANGEOVER_PENALTY_S,
    PROCESS_TIMES,
    STATION_DISTANCE_M,
    STATION_POWER,
    load_order,
)

LOGGER = logging.getLogger(__name__)

TICK_HZ = 20
TICK_S = 1.0 / TICK_HZ
TIME_SCALES = (1, 5, 10, 20)
SAFE_SPEED_MM_S = (100, 600)
RELEASE_SPACING_M = 1.5  # Matches run_simulation's default speed-coupled pacing.
UTILIZATION_WINDOW_S = 60.0
BELT_STAGES = {"belt_in", "belt_12", "belt_23", "belt_out"}
STATION_STAGES = ("s1", "s2", "s3")
QUEUE_STAGES = {"q1", "q2", "q3"}


@dataclass(slots=True)
class _Part:
    part_id: int
    part_type: str
    stage: str = "belt_in"
    x_m: float = -STATION_DISTANCE_M
    progress: float = 0.0
    belt_jitter_factor: float = 1.0
    processing_duration_s: float = 0.0
    processing_remaining_s: float = 0.0
    changeover_remaining_s: float = 0.0

    def public_state(self) -> dict[str, Any]:
        return {
            "part_id": self.part_id,
            "part_type": self.part_type,
            "stage": self.stage,
            "x_m": round(self.x_m, 4),
            "progress": round(min(1.0, max(0.0, self.progress)), 4),
            "stage_remaining_s": round(
                self.changeover_remaining_s + self.processing_remaining_s, 3
            ),
            "changeover_remaining_s": round(self.changeover_remaining_s, 3),
        }


class LiveCellSimulator:
    """Thread-safe real-time simulator for the linear S1 → S2 → S3 cell.

    Args:
        order: Part-type sequence; defaults to the shared ``load_order()``.
        time_scale: Virtual seconds advanced per wall-clock second (1, 5, 10,
            or 20). The default 10x makes a full demo order practical to view.
        noise: Apply seeded ±5% transfer and processing variation.
        seed: Seed for repeatable noise runs.
        on_part_complete: Optional fast callback invoked outside the cell lock
            with a completed part dictionary. SCADA should make this callback
            enqueue a pulse request; it must not perform Modbus I/O itself.
    """

    def __init__(
        self,
        order: Sequence[str] | None = None,
        time_scale: int = 10,
        noise: bool = False,
        seed: int = 42,
        on_part_complete: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._callback = on_part_complete
        self.seed = int(seed)
        self._rng = random.Random(self.seed)
        self._time_scale = 10
        self.set_time_scale(time_scale)
        self._noise = bool(noise)
        self._plc_state: dict[str, Any] = {
            "plc_connected": False,
            "system_start": False,
            "conveyor_run": False,
            "active_speed_mm_s": 350,
            "e_stop": False,
            "fault_s2": False,
        }
        self._order: list[str] = []
        self._strategy = "FIFO"
        self._parts: list[_Part] = []
        self._next_part_index = 0
        self._next_release_at_s = 0.0
        self._sim_elapsed_s = 0.0
        self._energy_kwh = 0.0
        self._live_power_kw = 0.0
        self._completed_parts = 0
        self._changeovers = 0
        self._last_s2_type: str | None = None
        self._station_busy_s = {"s1": 0.0, "s2": 0.0, "s3": 0.0}
        self._utilization_history: deque[
            tuple[float, dict[str, float]]
        ] = deque()
        self._active_part_ids: dict[str, int | None] = {
            "s1": None,
            "s2": None,
            "s3": None,
        }
        self.reset_order(order, strategy="FIFO")

    @property
    def time_scale(self) -> int:
        with self._lock:
            return self._time_scale

    @property
    def noise(self) -> bool:
        with self._lock:
            return self._noise

    def set_time_scale(self, value: int) -> None:
        if isinstance(value, bool) or value not in TIME_SCALES:
            raise ValueError(f"time_scale must be one of {TIME_SCALES}")
        with self._lock:
            self._time_scale = int(value)

    def set_noise(self, enabled: bool) -> None:
        with self._lock:
            self._noise = bool(enabled)
            # Reset the PRNG so repeated seeded noise runs are reproducible.
            self._rng = random.Random(self.seed)

    def update_plc_state(self, state: dict[str, Any] | None) -> None:
        """Replace the observed PLC snapshot; missing/disconnected means stop."""
        with self._lock:
            if not state or not bool(state.get("plc_connected", True)):
                self._plc_state = {
                    "plc_connected": False,
                    "system_start": False,
                    "conveyor_run": False,
                    "active_speed_mm_s": 0,
                    "e_stop": False,
                    "fault_s2": False,
                }
                return
            self._plc_state = {
                "plc_connected": True,
                "system_start": bool(state.get("system_start", False)),
                "conveyor_run": bool(state.get("conveyor_run", False)),
                "active_speed_mm_s": self._int_or_zero(
                    state.get("active_speed_mm_s", 0)
                ),
                "e_stop": bool(state.get("e_stop", False)),
                "fault_s2": bool(state.get("fault_s2", False)),
            }

    # Alias reads naturally in callers receiving the bridge's latest state.
    set_plc_state = update_plc_state

    @staticmethod
    def _int_or_zero(value: Any) -> int:
        try:
            return int(value)
        except (TypeError, ValueError, OverflowError):
            return 0

    def reset_order(
        self,
        sequence: Sequence[str] | None = None,
        strategy: str = "FIFO",
    ) -> None:
        """Start a clean batch using ``sequence`` or the shared order.

        ``SPT`` sorts by total route processing time while preserving the input
        order for equal-duration parts. Other optimizer strategies use the
        supplied sequence as-is. This method deliberately has no PLC side
        effects.
        """
        selected = list(load_order() if sequence is None else sequence)
        if not selected:
            raise ValueError("Order list cannot be empty.")
        invalid = [part_type for part_type in selected if part_type not in PROCESS_TIMES]
        if invalid:
            raise ValueError(f"Unknown part type(s): {invalid}")
        strategy_name = str(strategy).upper()
        if strategy_name == "SPT":
            selected = sorted(
                enumerate(selected),
                key=lambda item: (sum(PROCESS_TIMES[item[1]]), item[0]),
            )
            selected = [part_type for _, part_type in selected]

        with self._lock:
            self._order = selected
            self._strategy = strategy_name
            self._parts = []
            self._next_part_index = 0
            self._sim_elapsed_s = 0.0
            self._next_release_at_s = 0.0
            self._energy_kwh = 0.0
            self._live_power_kw = 0.0
            self._completed_parts = 0
            self._changeovers = 0
            self._last_s2_type = None
            self._station_busy_s = {"s1": 0.0, "s2": 0.0, "s3": 0.0}
            self._utilization_history.clear()
            self._active_part_ids = {"s1": None, "s2": None, "s3": None}
            self._rng = random.Random(self.seed)

    def _jitter_factor(self) -> float:
        return self._rng.uniform(0.95, 1.05) if self._noise else 1.0

    def _can_move(self) -> bool:
        speed = self._plc_state["active_speed_mm_s"]
        return (
            self._plc_state["plc_connected"]
            and self._plc_state["conveyor_run"]
            and not self._plc_state["e_stop"]
            and not self._plc_state["fault_s2"]
            and SAFE_SPEED_MM_S[0] <= speed <= SAFE_SPEED_MM_S[1]
        )

    def _is_powered(self) -> bool:
        return bool(
            self._plc_state["plc_connected"]
            and (self._plc_state["system_start"] or self._can_move())
        )

    def _part_by_id(self, part_id: int) -> _Part | None:
        # Parts are append-only within a batch and ids are one-based indices.
        index = part_id - 1
        if 0 <= index < len(self._parts):
            return self._parts[index]
        return None

    def _station_active(self, station: str) -> _Part | None:
        part_id = self._active_part_ids[station]
        return self._part_by_id(part_id) if part_id is not None else None

    def _instantaneous_power(self) -> float:
        if not self._is_powered():
            return 0.0
        if self._can_move():
            speed_m_s = self._plc_state["active_speed_mm_s"] / 1000.0
            total_kw = 0.25 + 4.5 * (speed_m_s**2)
        else:
            # The powered-but-halted conveyor remains at its existing idle draw.
            total_kw = 0.25
        for station, (active_kw, idle_kw) in STATION_POWER.items():
            station_key = station.lower()
            active_part = self._station_active(station_key)
            total_kw += active_kw if active_part is not None else idle_kw
        return total_kw

    def _spawn_if_due(self, slice_start_s: float, speed_m_s: float) -> None:
        if (
            self._next_part_index >= len(self._order)
            or slice_start_s + 1e-10 < self._next_release_at_s
        ):
            return
        part_type = self._order[self._next_part_index]
        part = _Part(
            part_id=self._next_part_index + 1,
            part_type=part_type,
            x_m=-STATION_DISTANCE_M,
            belt_jitter_factor=self._jitter_factor(),
        )
        self._parts.append(part)
        self._next_part_index += 1
        self._next_release_at_s = slice_start_s + RELEASE_SPACING_M / speed_m_s

    def _start_queued_part(self, station: str, stage: str) -> _Part | None:
        active = self._station_active(station)
        if active is not None:
            return active
        queued = next((part for part in self._parts if part.stage == stage), None)
        if queued is None:
            return None
        queued.stage = station
        duration = PROCESS_TIMES[queued.part_type][STATION_STAGES.index(station)]
        queued.processing_duration_s = duration * self._jitter_factor()
        queued.processing_remaining_s = queued.processing_duration_s
        if station == "s2":
            if self._last_s2_type is not None and self._last_s2_type != queued.part_type:
                queued.changeover_remaining_s = CHANGEOVER_PENALTY_S
                self._changeovers += 1
            self._last_s2_type = queued.part_type
        self._active_part_ids[station] = queued.part_id
        return queued

    def _process_station(self, station: str, queue_stage: str, dt_s: float) -> None:
        remaining_dt = dt_s
        # Consume a full virtual slice, starting the next queued part immediately
        # when the previous service finishes within the slice.
        while remaining_dt > 1e-12:
            part = self._start_queued_part(station, queue_stage)
            if part is None:
                return
            if station == "s2" and part.changeover_remaining_s > 0.0:
                elapsed = min(remaining_dt, part.changeover_remaining_s)
                part.changeover_remaining_s = max(
                    0.0, part.changeover_remaining_s - elapsed
                )
                self._station_busy_s[station] += elapsed
                remaining_dt -= elapsed
                if remaining_dt <= 1e-12:
                    return
            elapsed = min(remaining_dt, part.processing_remaining_s)
            part.processing_remaining_s = max(
                0.0, part.processing_remaining_s - elapsed
            )
            self._station_busy_s[station] += elapsed
            remaining_dt -= elapsed
            if part.processing_duration_s > 0:
                part.progress = 1.0 - (
                    part.processing_remaining_s / part.processing_duration_s
                )
            if part.processing_remaining_s > 1e-12:
                return

            part.progress = 1.0
            part.stage = {"s1": "belt_12", "s2": "belt_23", "s3": "belt_out"}[station]
            part.x_m = {"s1": 0.0, "s2": STATION_DISTANCE_M, "s3": 2 * STATION_DISTANCE_M}[station]
            part.progress = 0.0
            part.belt_jitter_factor = self._jitter_factor()
            part.processing_duration_s = 0.0
            part.processing_remaining_s = 0.0
            part.changeover_remaining_s = 0.0
            self._active_part_ids[station] = None

    def _move_belts(self, dt_s: float, speed_m_s: float) -> list[dict[str, Any]]:
        completed: list[dict[str, Any]] = []
        belt_limits = {
            "belt_in": (-STATION_DISTANCE_M, 0.0, "q1"),
            "belt_12": (0.0, STATION_DISTANCE_M, "q2"),
            "belt_23": (STATION_DISTANCE_M, 2 * STATION_DISTANCE_M, "q3"),
            "belt_out": (2 * STATION_DISTANCE_M, 3 * STATION_DISTANCE_M, "done"),
        }
        for part in self._parts:
            if part.stage not in BELT_STAGES:
                continue
            start_x, target_x, next_stage = belt_limits[part.stage]
            length_m = target_x - start_x
            distance_m = speed_m_s * dt_s / part.belt_jitter_factor
            part.x_m = min(target_x, part.x_m + distance_m)
            part.progress = min(1.0, max(0.0, (part.x_m - start_x) / length_m))
            if part.x_m + 1e-10 < target_x:
                continue
            part.stage = next_stage
            part.progress = 1.0 if next_stage == "done" else 0.0
            if next_stage == "done":
                self._completed_parts += 1
                completed.append(part.public_state())
        return completed

    def _advance_slice(self, dt_s: float, slice_start_s: float) -> list[dict[str, Any]]:
        if not self._can_move():
            return []
        speed_m_s = self._plc_state["active_speed_mm_s"] / 1000.0
        self._spawn_if_due(slice_start_s, speed_m_s)
        self._process_station("s1", "q1", dt_s)
        self._process_station("s2", "q2", dt_s)
        self._process_station("s3", "q3", dt_s)
        return self._move_belts(dt_s, speed_m_s)

    def _record_utilization_slice(
        self, slice_end_s: float, busy_before: dict[str, float]
    ) -> None:
        busy_delta = {
            station: self._station_busy_s[station] - busy_before[station]
            for station in STATION_STAGES
        }
        self._utilization_history.append((slice_end_s, busy_delta))
        cutoff = slice_end_s - UTILIZATION_WINDOW_S
        while self._utilization_history and self._utilization_history[0][0] <= cutoff:
            self._utilization_history.popleft()

    def step(self, wall_dt_s: float = TICK_S) -> dict[str, Any]:
        """Advance one wall-time interval; returns a consistent cell snapshot."""
        wall_dt_s = float(wall_dt_s)
        if not math.isfinite(wall_dt_s) or wall_dt_s < 0.0:
            raise ValueError("wall_dt_s must be a finite non-negative number")
        callbacks: list[dict[str, Any]] = []
        with self._lock:
            sim_dt_s = wall_dt_s * self._time_scale
            remaining = sim_dt_s
            while remaining > 1e-12:
                dt_s = min(TICK_S, remaining)
                slice_start_s = self._sim_elapsed_s
                busy_before = dict(self._station_busy_s)
                self._live_power_kw = self._instantaneous_power()
                self._energy_kwh += self._live_power_kw * dt_s / 3600.0
                callbacks.extend(self._advance_slice(dt_s, slice_start_s))
                self._sim_elapsed_s += dt_s
                self._record_utilization_slice(self._sim_elapsed_s, busy_before)
                remaining -= dt_s
            self._live_power_kw = self._instantaneous_power()
            snapshot = self._snapshot_unlocked()

        # The SCADA callback should be a quick queue put. Keep it outside the
        # lock so a caller cannot block readers of the live cell snapshot.
        if self._callback is not None:
            for completed in callbacks:
                try:
                    self._callback(completed)
                except Exception:  # Keep a bad integration callback from killing simulation.
                    LOGGER.exception("Live-cell completion callback failed")
        return snapshot

    def _snapshot_unlocked(self) -> dict[str, Any]:
        queues = {
            queue_stage: sum(part.stage == queue_stage for part in self._parts)
            for queue_stage in ("q1", "q2", "q3")
        }
        stations: dict[str, dict[str, Any]] = {}
        rolling_busy = {
            station: sum(sample[station] for _, sample in self._utilization_history)
            for station in STATION_STAGES
        }
        utilization_period_s = min(self._sim_elapsed_s, UTILIZATION_WINDOW_S)
        for station in STATION_STAGES:
            active = self._station_active(station)
            total_busy = self._station_busy_s[station]
            utilization = (
                100.0 * rolling_busy[station] / utilization_period_s
                if utilization_period_s > 0
                else 0.0
            )
            stations[station] = {
                "part_id": active.part_id if active else None,
                "part_type": active.part_type if active else None,
                "progress": active.progress if active else 0.0,
                "utilization_pct": utilization,
                "busy_s": total_busy,
                "changeover_remaining_s": (
                    active.changeover_remaining_s
                    if station == "s2" and active
                    else 0.0
                ),
            }
        plc = dict(self._plc_state)
        completed = self._completed_parts
        energy_per_part_wh = (
            self._energy_kwh * 1000.0 / completed if completed else 0.0
        )
        throughput_pph = (
            completed * 3600.0 / self._sim_elapsed_s
            if self._sim_elapsed_s > 0
            else 0.0
        )
        return {
            "plc_connected": plc["plc_connected"],
            "system_start": plc["system_start"],
            "conveyor_run": plc["conveyor_run"],
            "active_speed_mm_s": plc["active_speed_mm_s"],
            "e_stop": plc["e_stop"],
            "fault_s2": plc["fault_s2"],
            "time_scale": self._time_scale,
            "noise": self._noise,
            "active_strategy": self._strategy,
            "sim_elapsed_s": self._sim_elapsed_s,
            "live_power_kw": self._live_power_kw,
            "energy_kwh": self._energy_kwh,
            "energy_per_part_wh": energy_per_part_wh,
            "live_throughput_pph": throughput_pph,
            "changeovers": self._changeovers,
            "s2_in_changeover": bool(
                stations["s2"]["changeover_remaining_s"] > 0.0
            ),
            "changeover_remaining_s": stations["s2"]["changeover_remaining_s"],
            "completed_parts": completed,
            "total_parts": len(self._order),
            "next_part_id": self._next_part_index + 1,
            "queues": queues,
            "q1": queues["q1"],
            "q2": queues["q2"],
            "q3": queues["q3"],
            "stations": stations,
            "station_utilization_pct": {
                station: stations[station]["utilization_pct"]
                for station in STATION_STAGES
            },
            "s1_util_pct": stations["s1"]["utilization_pct"],
            "s2_util_pct": stations["s2"]["utilization_pct"],
            "s3_util_pct": stations["s3"]["utilization_pct"],
            "parts": [part.public_state() for part in self._parts],
        }

    def snapshot(self) -> dict[str, Any]:
        """Return a detached snapshot safe to serialize on the SCADA gateway."""
        with self._lock:
            self._live_power_kw = self._instantaneous_power()
            return self._snapshot_unlocked()

    def start(self) -> None:
        """Start the optional 20 Hz wall-clock loop; repeated calls are safe."""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                name="thinkforge-live-cell",
                daemon=True,
            )
            self._thread.start()

    def _run_loop(self) -> None:
        deadline = time.monotonic()
        while not self._stop_event.is_set():
            self.step(TICK_S)
            deadline += TICK_S
            delay = deadline - time.monotonic()
            if delay > 0:
                self._stop_event.wait(delay)
            else:
                # Avoid a catch-up burst when a callback or host stall overruns.
                deadline = time.monotonic()

    def stop(self, timeout: float | None = 2.0) -> None:
        """Stop the optional loop without changing product positions."""
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        with self._lock:
            if thread is self._thread and (thread is None or not thread.is_alive()):
                self._thread = None

    close = stop

    def __enter__(self) -> "LiveCellSimulator":
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.stop()


__all__ = ["LiveCellSimulator", "TIME_SCALES", "TICK_HZ", "TICK_S"]
