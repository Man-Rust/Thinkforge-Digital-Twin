import time
from bridge.plc_bridge import PLCBridge


def run_tests():
    plc = PLCBridge()

    try:
        print("\n========== PLC CONTRACT ACCEPTANCE TESTS ==========\n")

        # Reset inputs to clean state
        plc.write_coil("E_Stop", False)
        plc.write_coil("Fault_S2", False)
        plc.write_coil("System_Start", False)
        time.sleep(0.15)

        # 1. Connection and register reading
        speed = plc.read_register("Active_Speed")
        count = plc.read_register("Production_Count")
        print("[PASS] PLC connection")
        print(f"[INFO] Initial Active_Speed: {speed} mm/s | Production_Count: {count}")

        # 2. Start/Stop control + PLC-driven Conveyor_Run
        plc.write_coil("System_Start", True)
        time.sleep(0.15)
        assert plc.read_coil("System_Start") is True
        assert plc.read_coil("Conveyor_Run") is True, "PLC did not start Conveyor_Run"
        print("[PASS] Start control & Conveyor_Run interlock")

        # 3. Valid AI speed acceptance (400 -> 350 mm/s)
        r400 = plc.propose_ai_speed(400)
        assert r400["accepted"] and r400["active_speed_mm_s"] == 400, f"400 mm/s failed: {r400}"

        r350 = plc.propose_ai_speed(350)
        assert r350["accepted"] and r350["active_speed_mm_s"] == 350, f"350 mm/s failed: {r350}"
        print("[PASS] Valid AI speeds accepted (400 -> 350 mm/s)")

        # 4. PLC-level rejection of unsafe speeds (must preserve 350 mm/s)
        for unsafe_speed in (900, 700, 50):
            res = plc.propose_ai_speed(unsafe_speed)
            assert res["rejected"] is True, f"PLC failed to reject unsafe speed {unsafe_speed}: {res}"
            assert res["active_speed_mm_s"] == 350, f"PLC altered safe speed on {unsafe_speed}: {res}"
            print(f"[PASS] PLC rejected unsafe speed {unsafe_speed} mm/s (preserved 350 mm/s)")

        # 5. Emergency Stop and Station 2 fault interlocks
        for signal in ("E_Stop", "Fault_S2"):
            plc.write_coil(signal, True)
            time.sleep(0.15)
            assert plc.read_coil(signal) is True
            assert plc.read_coil("Conveyor_Run") is False, f"{signal} did not halt Conveyor_Run"

            plc.write_coil(signal, False)
            time.sleep(0.15)
            assert plc.read_coil(signal) is False
            print(f"[PASS] {signal} interlock halts conveyor and clears cleanly")

        # Clean shutdown
        plc.write_coil("System_Start", False)
        time.sleep(0.15)
        assert plc.read_coil("Conveyor_Run") is False
        print("[PASS] Clean system stop")

        print("\n========== ALL PLC TESTS PASSED ==========")

    finally:
        plc.close()


if __name__ == "__main__":
    run_tests()
