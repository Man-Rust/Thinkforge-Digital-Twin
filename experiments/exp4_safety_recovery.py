import argparse
import os
from pathlib import Path
import subprocess
import sys
import time

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from bridge.plc_bridge import PLCBridge
from data.db import init_db, get_telemetry_history, get_recent_events
from sim.factory import load_order, run_simulation

ROOT_DIR = Path(__file__).resolve().parents[1]
RESULTS_DIR = Path(__file__).resolve().parent / "results"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)


def run_exp4(mode: str = "mock") -> None:
    init_db()
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT_DIR)

    procs: list[subprocess.Popen] = []
    baseline_rows = get_telemetry_history(limit=1)
    start_tel_id = baseline_rows[-1]["id"] if baseline_rows else 0
    baseline_ev = get_recent_events(limit=1)
    start_ev_id = baseline_ev[0]["id"] if baseline_ev else 0

    try:
        if mode == "mock":
            print("[Exp4] Starting deterministic Mock PLC on 127.0.0.1:1502...")
            procs.append(
                subprocess.Popen(
                    [sys.executable, "bridge/mock_plc.py"],
                    cwd=ROOT_DIR,
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            )
            time.sleep(0.8)

        print("[Exp4] Starting 250 ms Modbus Bridge -> SQLite WAL poller...")
        procs.append(
            subprocess.Popen(
                [sys.executable, "bridge/plc_bridge.py"],
                cwd=ROOT_DIR,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        )
        time.sleep(0.8)

        plc = PLCBridge()
        try:
            plc.write_coil("E_Stop", False)
            plc.write_coil("Fault_S2", False)
            plc.write_coil("System_Start", False)
            time.sleep(0.5)

            print("[1/6] Starting line (System_Start=TRUE)...")
            plc.write_coil("System_Start", True)
            time.sleep(0.6)
            assert plc.read_coil("Conveyor_Run") is True, "Conveyor_Run should be TRUE after start"

            print("[2/6] Sending valid AI speed (250 mm/s)...")
            res_ok = plc.propose_ai_speed(250, settle_s=0.2)
            assert res_ok["accepted"] and res_ok["active_speed_mm_s"] == 250, f"Valid speed failed: {res_ok}"
            time.sleep(0.6)

            print("[3/6] Emitting 3 Part_Exit_Pulse edges on coil 10...")
            count_before = plc.read_register("Production_Count")
            for _ in range(3):
                plc.pulse_part_exit()
            count_after = plc.read_register("Production_Count")
            assert count_after == count_before + 3, f"Expected +3 parts, got {count_before} -> {count_after}"
            time.sleep(0.5)

            print("[4/6] Injecting UNSAFE AI speed (900 mm/s) -> verifying PLC rejection...")
            res_bad = plc.propose_ai_speed(900, settle_s=0.2)
            assert res_bad["rejected"] is True, f"PLC failed to reject 900 mm/s: {res_bad}"
            assert res_bad["active_speed_mm_s"] == 250, f"PLC altered safe speed: {res_bad}"
            time.sleep(0.8)

            print("[5/6] Injecting Station 2 Fault -> verifying halt & recovery...")
            plc.write_coil("Fault_S2", True)
            time.sleep(0.8)
            assert plc.read_coil("Conveyor_Run") is False, "Fault_S2 did not halt Conveyor_Run"

            res_fault_ai = plc.propose_ai_speed(300, settle_s=0.2)
            assert res_fault_ai["rejected"] is True, "PLC accepted AI command during active Fault_S2"
            assert plc.read_coil("Conveyor_Run") is False, "Conveyor restarted during active Fault_S2"
            time.sleep(0.5)

            plc.write_coil("Fault_S2", False)
            time.sleep(0.8)
            assert plc.read_coil("Conveyor_Run") is True, "Conveyor did not recover after clearing Fault_S2"

            print("[6/6] Injecting E-Stop -> verifying immediate shutdown...")
            plc.write_coil("E_Stop", True)
            time.sleep(0.6)
            assert plc.read_coil("Conveyor_Run") is False, "E_Stop did not halt Conveyor_Run"
            plc.write_coil("System_Start", False)
            plc.write_coil("E_Stop", False)
            time.sleep(0.6)
        finally:
            plc.close()
    finally:
        for p in reversed(procs):
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    p.kill()

    tel_rows = [r for r in get_telemetry_history(limit=500) if r["id"] > start_tel_id]
    ev_rows = [r for r in reversed(get_recent_events(limit=200)) if r["id"] > start_ev_id]

    assert tel_rows, "No SQLite telemetry rows were captured!"
    tel_df = pd.DataFrame(tel_rows)
    ev_df = pd.DataFrame(ev_rows)

    tel_df["step_s"] = (pd.to_datetime(tel_df["ts"]) - pd.to_datetime(tel_df["ts"].iloc[0])).dt.total_seconds().round(2)
    tel_df.to_csv(RESULTS_DIR / "exp4_safety_recovery_telemetry.csv", index=False)
    ev_df.to_csv(RESULTS_DIR / "exp4_safety_recovery_events.csv", index=False)

    order = load_order()
    pre_fault = run_simulation(order, conveyor_speed_m_s=0.25, noise=False, fault_s2_window=None)
    with_fault = run_simulation(order, conveyor_speed_m_s=0.25, noise=False, fault_s2_window=(2000.0, 2600.0))

    plt.style.use("seaborn-v0_8-whitegrid")
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6.2), dpi=150, sharex=True)

    ax1.step(tel_df["step_s"], tel_df["proposed_speed_mm_s"], where="post", label="AI Proposed Speed (Reg 1024)", color="#dc2626", linestyle="--", linewidth=1.8)
    ax1.step(tel_df["step_s"], tel_df["active_speed_mm_s"], where="post", label="PLC Validated Active Speed (Reg 1025)", color="#2563eb", linewidth=2.4)
    ax1.axhspan(100, 600, color="#10b981", alpha=0.10, label="PLC Safe Operating Band (100–600 mm/s)")
    ax1.set_ylabel("Speed (mm/s)")
    ax1.set_title(f"Experiment 4: Closed-Loop PLC Safety & Fault Recovery ({mode.upper()} PLC -> SQLite WAL)", fontsize=12, fontweight="bold")
    ax1.legend(loc="upper left", fontsize=8)

    ax2.step(tel_df["step_s"], tel_df["conveyor_run"], where="post", label="Conveyor_Run (Coil 1)", color="#059669", linewidth=2.2)
    ax2.step(tel_df["step_s"], tel_df["ai_speed_rejected"] * 0.85, where="post", label="AI_Speed_Rejected (Coil 3)", color="#d97706", linewidth=2.0)
    ax2.step(tel_df["step_s"], tel_df["fault_s2"] * 0.70, where="post", label="Fault_S2 (Coil 9)", color="#7c3aed", linewidth=2.0)
    ax2.step(tel_df["step_s"], tel_df["e_stop"] * 0.55, where="post", label="E_Stop (Coil 8)", color="#dc2626", linewidth=2.0)
    ax2.set_xlabel("Elapsed Closed-Loop Test Time (s)")
    ax2.set_ylabel("PLC Digital Coils")
    ax2.set_yticks([0, 1])
    ax2.set_yticklabels(["OFF", "ON"])
    ax2.legend(loc="upper right", fontsize=8, ncol=2)

    fig.tight_layout()
    fig.savefig(RESULTS_DIR / "plot_exp4_safety_recovery.png")
    plt.close(fig)

    print("\n=== Experiment 4 PASSED ===")
    print(f"  PLC Backend         : {mode.upper()} (127.0.0.1:1502)")
    print(f"  SQLite Telemetry    : {len(tel_df)} rows captured -> exp4_safety_recovery_telemetry.csv")
    print(f"  SQLite Events       : {len(ev_df)} events captured -> exp4_safety_recovery_events.csv")
    print(f"  900 mm/s Rejection  : VERIFIED (AI_Speed_Rejected=TRUE, Active_Speed preserved at 250 mm/s)")
    print(f"  Fault_S2 & E_Stop   : VERIFIED (Immediate Conveyor_Run=FALSE + safe restart recovery)")
    print(f"  Twin Throughput     : Normal={pre_fault['throughput_pph']} pph | 600s Fault={with_fault['throughput_pph']} pph (Downtime={with_fault['downtime_s']} s)")
    print(f"  Plot Saved          : {RESULTS_DIR / 'plot_exp4_safety_recovery.png'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Experiment 4: Closed-Loop PLC Safety & Recovery Proof")
    parser.add_argument("--mode", choices=["mock", "openplc"], default="mock", help="Use mock PLC or live OpenPLC Runtime")
    args = parser.parse_args()
    run_exp4(mode=args.mode)
