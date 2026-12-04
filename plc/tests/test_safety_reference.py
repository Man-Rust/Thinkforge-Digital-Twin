import unittest

from plc.safety_reference import PLCReference


class SafetyReferenceTests(unittest.TestCase):
    def setUp(self):
        self.plc = PLCReference()

    def test_default_speed(self):
        self.assertEqual(self.plc.state.active_speed_mm_s, 350)

    def test_valid_speed_accepted(self):
        state = self.plc.scan(
            system_start=True, e_stop=False, fault_s2=False,
            ai_apply_cmd=True, ai_proposed_speed_mm_s=500,
        )
        self.assertEqual(state.active_speed_mm_s, 500)
        self.assertFalse(state.ai_speed_rejected)
        self.assertTrue(state.conveyor_run)

    def test_900_speed_rejected_and_previous_speed_retained(self):
        state = self.plc.scan(
            system_start=True, e_stop=False, fault_s2=False,
            ai_apply_cmd=True, ai_proposed_speed_mm_s=900,
        )
        self.assertEqual(state.active_speed_mm_s, 350)
        self.assertTrue(state.ai_speed_rejected)

    def test_estop_overrides_start_and_ai(self):
        state = self.plc.scan(
            system_start=True, e_stop=True, fault_s2=False,
            ai_apply_cmd=True, ai_proposed_speed_mm_s=450,
        )
        self.assertFalse(state.conveyor_run)
        self.assertTrue(state.safety_latched)
        self.assertEqual(state.active_speed_mm_s, 350)
        self.assertTrue(state.ai_speed_rejected)

    def test_fault_overrides_start(self):
        state = self.plc.scan(
            system_start=True, e_stop=False, fault_s2=True,
        )
        self.assertFalse(state.conveyor_run)
        self.assertTrue(state.safety_latched)

    def test_recovery_requires_start_low_then_new_start(self):
        self.plc.scan(system_start=True, e_stop=True, fault_s2=False)
        state = self.plc.scan(system_start=True, e_stop=False, fault_s2=False)
        self.assertTrue(state.safety_latched)
        self.assertFalse(state.conveyor_run)
        state = self.plc.scan(system_start=False, e_stop=False, fault_s2=False)
        self.assertFalse(state.safety_latched)
        self.assertFalse(state.conveyor_run)
        state = self.plc.scan(system_start=True, e_stop=False, fault_s2=False)
        self.assertTrue(state.conveyor_run)

    def test_production_counts_rising_edges_only(self):
        for pulse in [False, True, True, True, False, True, False]:
            self.plc.scan(system_start=False, e_stop=False, fault_s2=False,
                          part_exit_pulse=pulse)
        self.assertEqual(self.plc.state.production_count, 2)


if __name__ == "__main__":
    unittest.main()
