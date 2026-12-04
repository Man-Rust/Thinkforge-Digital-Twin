"""Python reference model mirroring plc/main_plc.st for unit tests only.

This model helps test expected logic before the ST program is compiled in
OpenPLC. It is not a PLC runtime and does not prove the ST program was compiled.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class PLCState:
    active_speed_mm_s: int = 350
    production_count: int = 0
    safety_latched: bool = False
    previous_part_exit: bool = False
    ai_speed_rejected: bool = False
    conveyor_run: bool = False


class PLCReference:
    def __init__(self, state: PLCState | None = None):
        self.state = state or PLCState()

    def scan(
        self,
        *,
        system_start: bool,
        e_stop: bool,
        fault_s2: bool,
        ai_apply_cmd: bool = False,
        ai_proposed_speed_mm_s: int = 350,
        part_exit_pulse: bool = False,
    ) -> PLCState:
        s = self.state

        if e_stop or fault_s2:
            s.safety_latched = True

        if s.safety_latched and not e_stop and not fault_s2 and not system_start:
            s.safety_latched = False

        if ai_apply_cmd:
            if not 100 <= int(ai_proposed_speed_mm_s) <= 600:
                s.ai_speed_rejected = True
            elif e_stop or fault_s2 or s.safety_latched:
                s.ai_speed_rejected = True
            else:
                s.active_speed_mm_s = int(ai_proposed_speed_mm_s)
                s.ai_speed_rejected = False

        if part_exit_pulse and not s.previous_part_exit:
            s.production_count = min(32767, s.production_count + 1)
        s.previous_part_exit = bool(part_exit_pulse)

        s.conveyor_run = bool(
            system_start and not e_stop and not fault_s2 and not s.safety_latched
        )
        return s
