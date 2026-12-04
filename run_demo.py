import argparse
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
CONTRACT_PATH = ROOT_DIR / "config" / "contract.json"


def load_contract() -> dict:
    with open(CONTRACT_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def check_port(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def run_health_check() -> int:
    print("=== ThinkForge Pre-Integration Health Check ===\n")

    # 1. Contract check
    cfg = load_contract()
    host = cfg["modbus"]["host"]
    port = int(os.environ.get("THINKFORGE_MODBUS_PORT", cfg["modbus"]["port"]))
    min_s = cfg["safety_limits_mm_s"]["min_speed"]
    max_s = cfg["safety_limits_mm_s"]["max_speed"]
    print(f"[PASS] Loaded config/contract.json (Modbus {host}:{port}, Safe Speed {min_s}-{max_s} mm/s)")

    # 2. Digital Twin & Validation Error check
    sys.path.insert(0, str(ROOT_DIR))
    from sim.factory import generate_order, run_simulation
    from optimizer import run_optimizer

    order = generate_order(200, seed=42)
    det = run_simulation(order, conveyor_speed_m_s=0.35, noise=False)
    noisy = run_simulation(order, conveyor_speed_m_s=0.35, noise=True, seed=99)
    err_pct = abs(noisy["throughput_pph"] - det["throughput_pph"]) / noisy["throughput_pph"] * 100.0
    assert err_pct < 5.0, f"Twin error too high: {err_pct:.2f}%"
    print(f"[PASS] SimPy Digital Twin OK (Throughput validation error: {err_pct:.2f}% < 5.0%)")

    # 3. Optimizer & PLC Safety Bound check
    for method in ("ga", "ortools"):
        res = run_optimizer(order, method=method)
        spd = res["best_speed_mm_s"]
        assert min_s <= spd <= max_s, f"{method} proposed unsafe speed: {spd}"
        assert res["cost_j"] < 1.0, f"{method} did not beat FIFO baseline"
        print(
            f"[PASS] {res['strategy']:22s} | Cost J={res['cost_j']:.4f} | "
            f"Speed={spd} mm/s | Throughput={res['optimized']['throughput_pph']} pph"
        )

    # 4. Module availability & PLC port check
    bridge_ready = (ROOT_DIR / "bridge" / "plc_bridge.py").exists()
    hmi_ready = (ROOT_DIR / "dashboard" / "app.py").exists()
    plc_file_ready = (ROOT_DIR / "plc" / "main_plc.st").exists()
    plc_online = check_port(host, port)

    print("\n--- Integration Status ---")
    print(f"  Bridge (Harshdeep) : {'READY' if bridge_ready else 'PENDING PR'}")
    print(f"  HMI    (Harshdeep) : {'READY' if hmi_ready else 'PENDING PR'}")
    print(f"  PLC ST (Krish)     : {'READY' if plc_file_ready else 'PENDING PR'}")
    print(f"  Modbus {host}:{port} : {'ONLINE' if plc_online else 'OFFLINE (start OpenPLC or mock_plc)'}")
    return 0


def launch_stack(use_mock: bool) -> int:
    cfg = load_contract()
    host = cfg["modbus"]["host"]
    port = int(os.environ.get("THINKFORGE_MODBUS_PORT", cfg["modbus"]["port"]))

    required = [
        ROOT_DIR / "bridge" / "plc_bridge.py",
        ROOT_DIR / "dashboard" / "app.py",
    ]
    if use_mock:
        required.append(ROOT_DIR / "bridge" / "mock_plc.py")

    missing = [str(p.relative_to(ROOT_DIR)) for p in required if not p.exists()]
    if missing:
        print("Cannot launch full stack yet. Missing teammate files:")
        for m in missing:
            print(f"  - {m}")
        print("\nRun `python run_demo.py --mode check` until those branches are merged.")
        return 1

    if not use_mock and not check_port(host, port):
        print(f"OpenPLC Runtime not detected on {host}:{port}.")
        print("Start the OpenPLC Docker container first, or run with `--mode mock`.")
        return 1

    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT_DIR)
    procs: list[subprocess.Popen] = []

    try:
        if use_mock:
            print(f"[1/3] Starting local Mock PLC on port {port}...")
            procs.append(subprocess.Popen([sys.executable, "bridge/mock_plc.py"], cwd=ROOT_DIR, env=env))
            time.sleep(1.0)

        print("[2/3] Starting Modbus TCP Bridge & SQLite Historian...")
        procs.append(subprocess.Popen([sys.executable, "bridge/plc_bridge.py"], cwd=ROOT_DIR, env=env))
        time.sleep(1.0)

        print("[3/3] Launching Streamlit HMI (Press Ctrl+C here to stop everything)...")
        procs.append(
            subprocess.Popen(
                [sys.executable, "-m", "streamlit", "run", "dashboard/app.py"],
                cwd=ROOT_DIR,
                env=env,
            )
        )

        # Wait until Streamlit exits or user presses Ctrl+C
        procs[-1].wait()
    except KeyboardInterrupt:
        print("\nShutting down ThinkForge stack cleanly...")
    finally:
        for p in reversed(procs):
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    p.kill()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="ThinkForge Digital Twin Launcher & Health Checker")
    parser.add_argument(
        "--mode",
        choices=["check", "mock", "openplc"],
        default="check",
        help="check = run pre-viva self-test | mock = launch with Mock PLC | openplc = launch with OpenPLC Runtime",
    )
    args = parser.parse_args()

    if args.mode == "check":
        return run_health_check()
    return launch_stack(use_mock=(args.mode == "mock"))


if __name__ == "__main__":
    raise SystemExit(main())
