from bridge.plc_bridge import PLCBridge

plc = PLCBridge()
try:
    print("Initial state:", plc.read_all_state())

    result = plc.propose_ai_speed(350)
    print("Speed command:", result)

    if result["accepted"] and not plc.read_coil("E_Stop") and not plc.read_coil("Fault_S2"):
        plc.write_coil("System_Start", True)
        print("System_Start command sent.")
        print("Final state:", plc.read_all_state())
    else:
        print("Start withheld: speed rejected or safety fault active.")
finally:
    plc.close()
