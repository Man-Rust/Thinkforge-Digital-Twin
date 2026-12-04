cat << 'EOF' > sim/factory.py
from pathlib import Path
import random
import numpy as np
import pandas as pd
import simpy

ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_ORDER_PATH = ROOT_DIR / "data" / "order_500.csv"

# Processing times (seconds): (Station 1 Prep, Station 2 Bottleneck, Station 3 Inspect)
PROCESS_TIMES: dict[str, tuple[float, float, float]] = {
    "A": (6.0, 14.0, 5.0),
    "B": (8.0, 18.0, 6.0),
    "C": (5.0, 11.0, 4.0),
}

# Station power draw in kW: (active_kw, idle_kw)
STATION_POWER: dict[str, tuple[float, float]] = {
    "S1": (1.8, 0.3),
    "S2": (3.2, 0.5),
    "S3": (1.2, 0.2),
}

STATION_DISTANCE_M = 2.0        # Distance between consecutive stations
CHANGEOVER_PENALTY_S = 4.0      # Setup delay at S2 when product type switches


def generate_order(n_parts: int = 500, seed: int = 42, save_path: Path | None = None) -> list[str]:
    rng = random.Random(seed)
    order = rng.choices(["A", "B", "C"], weights=[0.40, 0.30, 0.30], k=n_parts)
    if save_path is not None:
        save_path.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame({"part_id": range(1, n_parts + 1), "part_type": order}).to_csv(save_path, index=False)
    return order


def load_order(path: Path = DEFAULT_ORDER_PATH) -> list[str]:
    if not path.exists():
        return generate_order(500, seed=42, save_path=path)
    return pd.read_csv(path)["part_type"].tolist()


def run_simulation(
    order: list[str],
    conveyor_speed_m_s: float = 0.35,
    release_interval_s: float | None = None,
    noise: bool = False,
    seed: int = 42,
    fault_s2_window: tuple[float, float] | None = None,
) -> dict:
    """
    Discrete-event digital twin of the 3-station smart manufacturing cell.
      - noise=False -> Deterministic Shadow Twin (used by fast-forward optimizer)
      - noise=True  -> Stochastic Virtual Cell (+/-5% jitter for twin validation)
      - release_interval_s -> Part dispatch pacing (defaults to speed-coupled release)
      - fault_s2_window -> Optional (start_s, end_s) breakdown at Station 2
    """
    if not order:
        raise ValueError("Order list cannot be empty.")

    rng = random.Random(seed)
    env = simpy.Environment()

    speed = max(0.10, min(0.60, float(conveyor_speed_m_s)))
    pacing = float(release_interval_s) if release_interval_s is not None else round(1.5 / speed, 3)
    travel_time = STATION_DISTANCE_M / speed

    s1 = simpy.Resource(env, capacity=1)
    s2 = simpy.Resource(env, capacity=1)
    s3 = simpy.Resource(env, capacity=1)

    stats = {
        "wait_times": [],
        "busy_time": {"S1": 0.0, "S2": 0.0, "S3": 0.0},
        "max_queue": 0,
        "downtime_s": 0.0,
        "changeovers": 0,
        "last_s2_type": None,
        "fault_applied": False,
    }

    def jitter(val: float) -> float:
        return val * rng.uniform(0.95, 1.05) if noise else val

    def process_part(part_type: str):
        t1, t2, t3 = PROCESS_TIMES[part_type]

        # Station 1: Initial Processing
        yield env.timeout(jitter(travel_time))
        q_enter = env.now
        with s1.request() as req:
            stats["max_queue"] = max(stats["max_queue"], len(s1.queue))
            yield req
            stats["wait_times"].append(env.now - q_enter)
            dur = jitter(t1)
            stats["busy_time"]["S1"] += dur
            yield env.timeout(dur)

        # Station 2: Bottleneck + Changeover + Optional Breakdown
        yield env.timeout(jitter(travel_time))
        q_enter = env.now
        with s2.request() as req:
            stats["max_queue"] = max(stats["max_queue"], len(s2.queue))
            yield req
            stats["wait_times"].append(env.now - q_enter)

            if (
                fault_s2_window is not None
                and not stats["fault_applied"]
                and fault_s2_window[0] <= env.now < fault_s2_window[1]
            ):
                stats["fault_applied"] = True
                repair_time = fault_s2_window[1] - env.now
                stats["downtime_s"] += repair_time
                yield env.timeout(repair_time)

            setup = 0.0
            if stats["last_s2_type"] is not None and stats["last_s2_type"] != part_type:
                setup = CHANGEOVER_PENALTY_S
                stats["changeovers"] += 1
            stats["last_s2_type"] = part_type

            dur = jitter(t2 + setup)
            stats["busy_time"]["S2"] += dur
            yield env.timeout(dur)

        # Station 3: Inspection & Sorting
        yield env.timeout(jitter(travel_time))
        q_enter = env.now
        with s3.request() as req:
            stats["max_queue"] = max(stats["max_queue"], len(s3.queue))
            yield req
            stats["wait_times"].append(env.now - q_enter)
            dur = jitter(t3)
            stats["busy_time"]["S3"] += dur
            yield env.timeout(dur)

    def dispatcher():
        for part_type in order:
            env.process(process_part(part_type))
            yield env.timeout(pacing)

    env.process(dispatcher())
    env.run()

    makespan_s = env.now
    active_run_s = max(makespan_s - stats["downtime_s"], 1.0)

    # Energy (kWh): quadratic conveyor motor draw + active/idle station power
    conveyor_kw = 0.25 + 4.5 * (speed ** 2)
    energy_kwh = (conveyor_kw * active_run_s) / 3600.0
    for st, (p_act, p_idle) in STATION_POWER.items():
        busy = stats["busy_time"][st]
        idle = max(makespan_s - busy, 0.0)
        energy_kwh += (busy * p_act + idle * p_idle) / 3600.0

    s1_util_pct = (stats["busy_time"]["S1"] / makespan_s) * 100.0
    s2_util_pct = (stats["busy_time"]["S2"] / makespan_s) * 100.0
    s3_util_pct = (stats["busy_time"]["S3"] / makespan_s) * 100.0
    utilization_pct = (s1_util_pct + s2_util_pct + s3_util_pct) / 3.0

    return {
        "makespan_s": round(makespan_s, 2),
        "throughput_pph": round((len(order) / makespan_s) * 3600.0, 2),
        "avg_wait_s": round(float(np.mean(stats["wait_times"])), 2),
        "utilization_pct": round(utilization_pct, 2),
        "s1_util_pct": round(s1_util_pct, 2),
        "s2_util_pct": round(s2_util_pct, 2),
        "s3_util_pct": round(s3_util_pct, 2),
        "max_queue": int(stats["max_queue"]),
        "downtime_s": round(stats["downtime_s"], 2),
        "changeovers": int(stats["changeovers"]),
        "energy_kwh": round(energy_kwh, 4),
        "energy_per_part_wh": round((energy_kwh * 1000.0) / len(order), 2),
        "conveyor_speed_m_s": round(speed, 3),
        "release_interval_s": round(pacing, 3),
    }


if __name__ == "__main__":
    order = generate_order(500, seed=42, save_path=DEFAULT_ORDER_PATH)
    det = run_simulation(order, conveyor_speed_m_s=0.35, noise=False)
    noisy = run_simulation(order, conveyor_speed_m_s=0.35, noise=True, seed=99)
    fault = run_simulation(order, conveyor_speed_m_s=0.35, fault_s2_window=(2000.0, 2600.0))

    err_tp = abs(noisy["throughput_pph"] - det["throughput_pph"]) / noisy["throughput_pph"] * 100.0
    err_en = abs(noisy["energy_kwh"] - det["energy_kwh"]) / noisy["energy_kwh"] * 100.0

    print("=== Generated data/order_500.csv (500 parts) ===")
    print("Deterministic Twin (FIFO):", det)
    print("Noisy Virtual Cell (FIFO):", noisy)
    print("Station 2 Breakdown Test :", fault)
    print(f"Twin Validation Error -> Throughput: {err_tp:.2f}% | Energy: {err_en:.2f}%")
EOF