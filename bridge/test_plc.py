from bridge.plc_bridge import PLCBridge


def run_tests():
    plc = PLCBridge()

    try:
        print("\n========== PLC BRIDGE TESTS ==========\n")

        # 1. Connection and register reading
        speed = plc.read_register("Active_Speed")
        count = plc.read_register("Production_Count")

        print("[PASS] PLC connection")
        print(f"[INFO] Active speed: {speed} mm/s")
        print(f"[INFO] Production count: {count}")

        # 2. Start/Stop control
        plc.write_coil("System_Start", True)
        assert plc.read_coil("System_Start") is True

        plc.write_coil("System_Start", False)
        assert plc.read_coil("System_Start") is False

        print("[PASS] Start/Stop control")

        # 3. Speed register writing
        plc.write_register("AI_Proposed_Speed", 400)
        assert plc.read_register("AI_Proposed_Speed") == 400

        plc.write_register("AI_Proposed_Speed", 350)
        print("[PASS] Speed register writing")

        # 4. Safety limit validation
        for unsafe_speed in [700, 50]:
            try:
                plc.write_register("AI_Proposed_Speed", unsafe_speed)
                raise AssertionError(
                    f"Unsafe speed {unsafe_speed} was accepted!"
                )
            except ValueError:
                print(f"[PASS] Rejected unsafe speed: {unsafe_speed}")

        # 5. Emergency Stop and Station 2 fault signals
        for signal in ["E_Stop", "Fault_S2"]:
            plc.write_coil(signal, True)
            assert plc.read_coil(signal) is True

            plc.write_coil(signal, False)
            assert plc.read_coil(signal) is False

            print(f"[PASS] {signal} signal")

        print("\n========== ALL TESTS COMPLETED ==========")

    finally:
        plc.close()


if __name__ == "__main__":
    run_tests()
