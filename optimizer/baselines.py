from sim.factory import PROCESS_TIMES, load_order, run_simulation
from optimizer.objective import compute_cost


def run_fifo(
    order: list[str],
    speed_m_s: float = 0.35,
    fault_s2_window: tuple[float, float] | None = None,
) -> dict:
    metrics = run_simulation(
        order,
        conveyor_speed_m_s=speed_m_s,
        fault_s2_window=fault_s2_window,
    )
    return {
        "strategy": "FIFO (Baseline)",
        "sequence": list(order),
        "metrics": metrics,
        "cost_j": 1.0,
    }


def run_spt(
    order: list[str],
    fifo_ref: dict,
    speed_m_s: float = 0.35,
    fault_s2_window: tuple[float, float] | None = None,
) -> dict:
    # Shortest Processing Time: sort parts by total station time (C -> A -> B)
    spt_seq = sorted(order, key=lambda p: sum(PROCESS_TIMES[p]))
    metrics = run_simulation(
        spt_seq,
        conveyor_speed_m_s=speed_m_s,
        fault_s2_window=fault_s2_window,
    )
    return {
        "strategy": "SPT (Heuristic)",
        "sequence": spt_seq,
        "metrics": metrics,
        "cost_j": round(compute_cost(metrics, fifo_ref), 4),
    }


if __name__ == "__main__":
    order = load_order()
    fifo = run_fifo(order)
    spt = run_spt(order, fifo["metrics"])
    print("FIFO:", fifo["metrics"], "| Cost J:", fifo["cost_j"])
    print("SPT :", spt["metrics"], "| Cost J:", spt["cost_j"])