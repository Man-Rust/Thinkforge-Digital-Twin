from bridge.plc_bridge import PLCBridge
from sim.factory import load_order, run_simulation


MIN_SPEED = 100
MAX_SPEED = 600

# Simulated Station 2 breakdown window
FAULT_WINDOW = (2000.0, 2600.0)


def main():
    plc = PLCBridge()

    try:
        print("\n========== PLC DIGITAL TWIN ==========\n")

        # 1. Read PLC safety signals
        emergency = plc.read_coil("E_Stop")
        system_start = plc.read_coil("System_Start")

        if emergency:
            plc.write_coil("Conveyor_Run", False)
            print("EMERGENCY STOP ACTIVE. Simulation blocked.")
            return

        if not system_start:
            plc.write_coil("Conveyor_Run", False)
            print("System is OFF. Turn System_Start ON first.")
            return

        # 2. Process AI speed command
        if plc.read_coil("AI_Apply_Cmd"):
            proposed_speed = plc.read_register("AI_Proposed_Speed")

            if MIN_SPEED <= proposed_speed <= MAX_SPEED:
                plc.write_register("Active_Speed", proposed_speed)
                plc.write_coil("AI_Speed_Rejected", False)

                print(f"AI speed accepted: {proposed_speed} mm/s")
            else:
                plc.write_coil("AI_Speed_Rejected", True)
                print(f"AI speed rejected: {proposed_speed} mm/s")

            plc.write_coil("AI_Apply_Cmd", False)

        # 3. Read active conveyor speed
        speed_mm_s = plc.read_register("Active_Speed")

        if not MIN_SPEED <= speed_mm_s <= MAX_SPEED:
            raise ValueError("Active conveyor speed is outside safety limits.")

        speed_m_s = speed_mm_s / 1000.0

        print(f"Active speed: {speed_mm_s} mm/s")
        print(f"Simulation speed: {speed_m_s} m/s")

        # 4. Read Station 2 fault signal
        fault_active = plc.read_coil("Fault_S2")

        if fault_active:
            print("Station 2 fault scenario ENABLED.")
            fault_window = FAULT_WINDOW
        else:
            print("Station 2 fault scenario DISABLED.")
            fault_window = None

        # 5. Load production order
        order = load_order()

        print(f"Production order loaded: {len(order)} parts")

        # 6. Start conveyor and simulation
        plc.write_coil("Conveyor_Run", True)

        print("\nStarting Digital Twin Simulation...\n")

        results = run_simulation(
            order=order,
            conveyor_speed_m_s=speed_m_s,
            noise=False,
            fault_s2_window=fault_window,
        )

        # 7. Send production feedback to PLC
        plc.write_register("Production_Count", len(order))

        print("\n========== SIMULATION RESULTS ==========")

        for key, value in results.items():
            print(f"{key}: {value}")

        print("\nProduction count sent to PLC:", len(order))
        print("Digital Twin execution completed.")

    except Exception as error:
        print("\nIntegration error:", error)

    finally:
        try:
            plc.write_coil("Conveyor_Run", False)
            print("Conveyor_Run: OFF")
        except Exception:
            pass

        plc.close()


if __name__ == "__main__":
    main()