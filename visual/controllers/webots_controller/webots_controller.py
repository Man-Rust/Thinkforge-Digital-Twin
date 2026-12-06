"""ThinkForge Webots Supervisor controller.

Reads the existing Harshdeep SQLite historian in read-only mode. Conveyor
movement follows PLC Conveyor_Run and Active_Speed telemetry. The S2, E-stop
and AI-rejection LEDs follow the latest PLC snapshot. The diverter reacts to a
rising PLC Production_Count.

This starter animates representative products along the belt. It does not yet
claim per-part, per-station SimPy synchronization because the current shared
SQLite schema records completions and PLC snapshots, not each part's live
station position. Add a documented station-state event/table when Manan exposes
that live data in a later integration PR.
"""
from __future__ import annotations

import json
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import urlopen

from controller import Supervisor


def project_root() -> Path:
    # .../visual/controllers/webots_controller/webots_controller.py -> repo root
    return Path(__file__).resolve().parents[3]


ROOT = project_root()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from data.db import DEFAULT_DB_PATH, get_latest_telemetry

SCADA_URL = os.environ.get("THINKFORGE_SCADA_URL", "").strip().rstrip("/")

POLL_INTERVAL_S = 0.25
BELT_MIN_X = -3.15
BELT_MAX_X = 3.15
BELT_LENGTH = BELT_MAX_X - BELT_MIN_X
ROLLER_COUNT = 18


def read_latest_snapshot() -> dict | None:
    """Read telemetry from remote SCADA HTTP snapshot (LAN) or local SQLite WAL."""
    if SCADA_URL:
        try:
            with urlopen(f"{SCADA_URL}/api/telemetry/latest", timeout=0.6) as resp:
                if resp.status == 200:
                    payload = json.loads(resp.read().decode("utf-8"))
                    if isinstance(payload, dict) and payload.get("ok"):
                        return payload.get("telemetry")
        except Exception as exc:
            print(f"[ThinkForge Webots] Remote SCADA telemetry unavailable: {exc}", file=sys.stderr)
            return None
        return None
    try:
        return get_latest_telemetry()
    except Exception as exc:
        print(f"[ThinkForge Webots] Historian read unavailable: {exc}", file=sys.stderr)
        return None


def set_led_color(supervisor: Supervisor, def_name: str, color: list[float]) -> None:
    node = supervisor.getFromDef(def_name)
    if node is None:
        return
    children = node.getField("children")
    if children is None or children.getCount() < 1:
        return
    shape = children.getMFNode(0)
    if shape is None:
        return
    appearance_field = shape.getField("appearance")
    appearance = appearance_field.getSFNode() if appearance_field else None
    if appearance is None:
        return
    color_field = appearance.getField("baseColor")
    if color_field:
        color_field.setSFColor(color)


def main() -> None:
    robot = Supervisor()
    time_step_ms = int(robot.getBasicTimeStep())
    time_step_s = time_step_ms / 1000.0

    part_defs = ["PART_A", "PART_B", "PART_C"]
    part_nodes = {}
    part_fields = {}
    initial_positions = {}
    for index, def_name in enumerate(part_defs):
        node = robot.getFromDef(def_name)
        if node is None:
            raise RuntimeError(f"Missing Webots DEF node: {def_name}")
        field = node.getField("translation")
        part_nodes[def_name] = node
        part_fields[def_name] = field
        initial_positions[def_name] = list(field.getSFVec3f())

    diverter = robot.getFromDef("SORT_DIVERTER")
    if diverter is None:
        raise RuntimeError("Missing Webots DEF node: SORT_DIVERTER")
    diverter_rotation = diverter.getField("rotation")

    roller_rotations = []
    for index in range(ROLLER_COUNT):
        roller = robot.getFromDef(f"ROLLER_{index:02d}")
        if roller is None:
            raise RuntimeError(f"Missing Webots DEF node: ROLLER_{index:02d}")
        roller_rotations.append(roller.getField("rotation"))

    press_ram = robot.getFromDef("PRESS_RAM")
    robot_arm = robot.getFromDef("ROBOT_ARM")
    if press_ram is None or robot_arm is None:
        raise RuntimeError("Missing animated press or inspection arm")
    press_translation = press_ram.getField("translation")
    arm_rotation = robot_arm.getField("rotation")
    press_home = list(press_translation.getSFVec3f())

    active_speed_m_s = 0.35
    conveyor_run = False  # Fail closed until a connected PLC snapshot arrives.
    e_stop = False
    fault_s2 = False
    ai_rejected = False
    last_count = None
    production_count = 0
    diverter_trigger_time = -100.0
    last_poll_time = -POLL_INTERVAL_S
    sim_time = 0.0
    phase_positions = {name: initial_positions[name][0] for name in part_defs}

    if SCADA_URL:
        print(f"[ThinkForge Webots] Remote LAN telemetry mode: {SCADA_URL}/api/telemetry/latest")
    else:
        print(f"[ThinkForge Webots] Local SQLite historian mode: {DEFAULT_DB_PATH}")
    while robot.step(time_step_ms) != -1:
        sim_time = robot.getTime()

        if sim_time - last_poll_time >= POLL_INTERVAL_S:
            snapshot = read_latest_snapshot()
            last_poll_time = sim_time
            telemetry_fresh = False
            if snapshot and "telemetry_fresh" in snapshot:
                # Trust SCADA server-side freshness in LAN mode to avoid cross-laptop clock skew.
                telemetry_fresh = bool(snapshot.get("telemetry_fresh"))
            elif snapshot and snapshot.get("ts"):
                try:
                    stamp = datetime.fromisoformat(str(snapshot["ts"]).replace("Z", "+00:00"))
                    if stamp.tzinfo is None:
                        stamp = stamp.replace(tzinfo=timezone.utc)
                    telemetry_fresh = (datetime.now(timezone.utc) - stamp).total_seconds() <= 2.0
                except (TypeError, ValueError):
                    telemetry_fresh = False
            if snapshot and bool(snapshot.get("plc_connected", 0)) and telemetry_fresh:
                conveyor_run = bool(snapshot.get("conveyor_run", 0))
                e_stop = bool(snapshot.get("e_stop", 0))
                fault_s2 = bool(snapshot.get("fault_s2", 0))
                ai_rejected = bool(snapshot.get("ai_speed_rejected", 0))
                raw_speed = snapshot.get("active_speed_mm_s")
                speed_mm_s = 350 if raw_speed is None else int(raw_speed)
                # Defensive rendering guard. Invalid telemetry stops the visual belt;
                # the PLC remains the only authority that accepts a speed setpoint.
                if not 100 <= speed_mm_s <= 600:
                    conveyor_run = False
                    active_speed_m_s = 0.0
                else:
                    active_speed_m_s = speed_mm_s / 1000.0
                count = int(snapshot.get("production_count") or 0)
                production_count = count
                if last_count is None:
                    last_count = count
                elif count > last_count:
                    diverter_trigger_time = sim_time
                    last_count = count
                elif count < last_count:
                    # PLC counter may be reset at the start of a new demo run.
                    last_count = count
            else:
                # Disconnected/missing telemetry: stop the visual conveyor.
                conveyor_run = False
                if snapshot is None:
                    e_stop = False
                    fault_s2 = False
                    ai_rejected = False

        if conveyor_run:
            dx = active_speed_m_s * time_step_s
            for def_name in part_defs:
                x = phase_positions[def_name] + dx
                if x > BELT_MAX_X:
                    x = BELT_MIN_X
                phase_positions[def_name] = x
                y, z = initial_positions[def_name][1], initial_positions[def_name][2]
                part_fields[def_name].setSFVec3f([x, y, z])
            # Cylinders are aligned across the belt; their axle spin tracks PLC speed.
            spin = (sim_time * active_speed_m_s / 0.075) % (2.0 * math.pi)
            half = spin / 2.0
            # Rotate around world Z while retaining the X quarter-turn that
            # places each roller axle across the belt.
            qx = math.sin(math.pi / 4.0)
            qw = math.cos(math.pi / 4.0)
            qz = math.sin(half)
            qsw = math.cos(half)
            for rotation in roller_rotations:
                rotation.setSFRotation(
                    [
                        qx * qsw,
                        qx * qz,
                        qw * qz,
                        2.0 * math.acos(max(-1.0, min(1.0, qw * qsw))),
                    ]
                )
        press_phase = max(0.0, min(1.0, (sim_time - diverter_trigger_time) / 0.7))
        press_stroke = 0.0 if press_phase >= 1.0 else 0.24 * math.sin(math.pi * press_phase)
        if conveyor_run:
            press_stroke = 0.08 * (0.5 + 0.5 * math.sin(sim_time * 2.4))
        press_translation.setSFVec3f([press_home[0], press_home[1] - press_stroke, press_home[2]])
        arm_rotation.setSFRotation([0.0, 1.0, 0.0, 0.12 * math.sin(sim_time * 1.1) if conveyor_run else 0.0])

        # Status LEDs: green=healthy/running, red=fault, amber=rejection.
        run_color = [0.1, 0.75, 0.2] if conveyor_run else [0.28, 0.30, 0.33]
        set_led_color(robot, "S1_LED", run_color)
        set_led_color(robot, "S2_LED", [0.95, 0.08, 0.04] if fault_s2 else run_color)
        set_led_color(robot, "S3_LED", run_color)
        set_led_color(robot, "ESTOP_LED", [1.0, 0.02, 0.02] if e_stop else [0.28, 0.30, 0.33])
        set_led_color(robot, "REJECT_LED", [1.0, 0.48, 0.02] if ai_rejected else [0.28, 0.30, 0.33])
        state = "RUNNING" if conveyor_run else "STOPPED"
        if e_stop:
            state = "E-STOP"
        elif fault_s2:
            state = "S2 FAULT"
        elif ai_rejected:
            state = "AI SETPOINT REJECTED"
        robot.setLabel(
            0,
            f"THINKFORGE  |  DIGITAL TWIN\nLINE: {state}   |   "
            f"SPEED: {active_speed_m_s * 1000:.0f} mm/s   |   OUTPUT: {production_count}",
            0.02,
            0.025,
            0.035,
            0xE9F2FF,
            0.0,
            "Arial",
        )

        # Swing the diverter briefly when the PLC production counter increments.
        elapsed = sim_time - diverter_trigger_time
        if 0.0 <= elapsed <= 0.5:
            angle = 0.65 * math.sin(math.pi * elapsed / 0.5)
        else:
            angle = 0.0
        diverter_rotation.setSFRotation([0.0, 1.0, 0.0, angle])


if __name__ == "__main__":
    main()
