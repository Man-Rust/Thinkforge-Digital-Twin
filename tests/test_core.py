cat << 'EOF' > tests/test_core.py
import json
from pathlib import Path
import unittest

from pexpect import EOF

from sim.factory import generate_order, run_simulation
from optimizer import run_optimizer

ROOT_DIR = Path(__file__).resolve().parents[1]
REQUIRED_KPIS = {
    "makespan_s",
    "throughput_pph",
    "avg_wait_s",
    "utilization_pct",
    "s1_util_pct",
    "s2_util_pct",
    "s3_util_pct",
    "max_queue",
    "downtime_s",
    "changeovers",
    "energy_kwh",
    "energy_per_part_wh",
    "conveyor_speed_m_s",
    "release_interval_s",
}


class TestThinkForgeCore(unittest.TestCase):
    def test_contract_json_integrity(self):
        cfg = json.loads((ROOT_DIR / "config" / "contract.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["modbus"]["host"], "127.0.0.1")
        self.assertEqual(cfg["modbus"]["port"], 1502)
        self.assertEqual(cfg["safety_limits_mm_s"]["min_speed"], 100)
        self.assertEqual(cfg["safety_limits_mm_s"]["max_speed"], 600)

    def test_progressive_batch_sizes(self):
        for n in (5, 20, 100, 500):
            order = generate_order(n_parts=n, seed=42)
            res = run_simulation(order, conveyor_speed_m_s=0.35, noise=False)
            self.assertTrue(REQUIRED_KPIS.issubset(res.keys()))
            self.assertGreater(res["makespan_s"], 0.0)
            self.assertGreater(res["throughput_pph"], 0.0)
            self.assertGreater(res["energy_kwh"], 0.0)
            self.assertGreater(res["s2_util_pct"], res["s1_util_pct"])
            self.assertGreater(res["s2_util_pct"], res["s3_util_pct"])

    def test_twin_accuracy_under_noise(self):
        order = generate_order(500, seed=42)
        det = run_simulation(order, conveyor_speed_m_s=0.35, noise=False)
        noisy = run_simulation(order, conveyor_speed_m_s=0.35, noise=True, seed=99)
        err_pct = abs(noisy["throughput_pph"] - det["throughput_pph"]) / noisy["throughput_pph"] * 100.0
        self.assertLess(err_pct, 5.0)

    def test_station2_breakdown_records_downtime(self):
        order = generate_order(200, seed=42)
        normal = run_simulation(order, conveyor_speed_m_s=0.35)
        fault = run_simulation(order, conveyor_speed_m_s=0.35, fault_s2_window=(800.0, 1400.0))
        self.assertGreater(fault["downtime_s"], 500.0)
        self.assertLess(fault["throughput_pph"], normal["throughput_pph"])

    def test_optimizers_valid_permutation_and_plc_bounds(self):
        order = generate_order(100, seed=42)
        expected_counts = {p: order.count(p) for p in ("A", "B", "C")}
        for method in ("ga", "ortools"):
            res = run_optimizer(order, method=method)
            self.assertTrue(100 <= res["best_speed_mm_s"] <= 600)
            self.assertLess(res["cost_j"], 1.0)
            seq_counts = {p: res["sequence"].count(p) for p in ("A", "B", "C")}
            self.assertEqual(seq_counts, expected_counts)


if __name__ == "__main__":
    unittest.main()
EOF