# OpenPLC program notes

Use `main_plc.st` as the single Structured Text Program POU named `main`.

## State machine

- E-stop or Station 2 fault sets `Safety_Latched`.
- The conveyor output is false while either input is active or the latch is set.
- To reset: clear both inputs, set System_Start false, allow one PLC scan, then set System_Start true.
- A speed proposal is accepted only when 100..600 mm/s and no safety interlock/latch is active.
- An invalid speed is rejected, `AI_Speed_Rejected` is set, and previous Active_Speed is retained.
- `AI_Apply_Cmd` is auto-reset.
- Production count increments on the rising edge of coil 10 only.

## Modbus verification

Use `python scripts/test_openplc_modbus.py` for read-only status and
`python scripts/test_openplc_modbus.py --apply-unsafe-test` for the deliberate 900 mm/s
rejection test against the software runtime only.

The `%QX`/`%MW` address mapping must be checked in the selected Editor/runtime and
confirmed over Modbus. Do not change the published address map without team approval.
