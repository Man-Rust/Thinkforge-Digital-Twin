import argparse
from bridge.plc_bridge import PLCBridge
from data.db import init_db, log_event
from sim.factory import generate_order, load_order, run_simulation


def main():
    parser = argparse.ArgumentParser(description="Run SimPy Digital Twin driven by PLC-validated state")
    parser.add_argument("--parts", type=int, default=500, help="Number of parts (use 5 for quick pulse test)")
    parser.add_argument("--max-pulses", type=int, default=5, help="Max real-time Part_Exit_Pulse edges to emit")
    args = parser.parse_args()

    init_db()
    plc = PLCBridge()

    try:
        state = plc.read_all_state()
        print("\n========== PLC-DRIVEN DIGITAL TWIN ==========")
        print(f"PLC State -> Start:{state['system_start']} | Run:{state['conveyor_run']} | "
              f"E_Stop:{state['e_stop']} | Fault_S2:{state['fault_s2']} | Speed:{state['active_speed_mm_s']} mm/s")

        if state["e_stop"]:
            print("BLOCKED by PLC: E_Stop is active.")
            return
        if state["fault_s2"]:
            print("BLOCKED by PLC: Station 2 Fault interlock is active.")
            return
        if not state["conveyor_run"]:
            print("BLOCKED by PLC: Conveyor_Run is FALSE (turn System_Start ON first).")
            return

        speed_mm_s = state["active_speed_mm_s"]
        speed_m_s = speed_mm_s / 1000.0
        order = load_order() if args.parts == 500 else generate_order(args.parts, seed=42)

        print(f"Running SimPy Twin for {len(order)} parts at PLC-validated speed {speed_m_s:.3f} m/s...")
        results = run_simulation(order=order, conveyor_speed_m_s=speed_m_s, noise=False)

        pulses = min(len(order), args.max_pulses)
        print(f"Sending {pulses} rising-edge Part_Exit_Pulse signals on coil 10...")
        for _ in range(pulses):
            plc.pulse_part_exit()

        new_count = plc.read_register("Production_Count")
        log_event(
            "SIMULATION_COMPLETED",
            f"Simulated {len(order)} parts at {speed_mm_s} mm/s -> throughput={results['throughput_pph']} pph",
            active_speed_mm_s=speed_mm_s,
            production_count=new_count,
        )

        print("\n========== SIMULATION KPIs ==========")
        for k, v in results.items():
            print(f"  {k}: {v}")
        print(f"PLC Production_Count register (1026): {new_count}")
    finally:
        plc.close()


if __name__ == "__main__":
    main()
