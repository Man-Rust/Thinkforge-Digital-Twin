from optimizer.baselines import run_fifo, run_spt
from optimizer.ga_deap import optimize_with_ga
from optimizer.ortools_solver import optimize_with_ortools


def run_optimizer(
    order: list[str],
    method: str = "ga",
    fault_s2_window: tuple[float, float] | None = None,
) -> dict:
    """Unified entry point for Harshdeep's HMI dashboard and validation scripts."""
    fifo = run_fifo(order, fault_s2_window=fault_s2_window)
    if method == "ortools":
        opt = optimize_with_ortools(order, fifo_ref=fifo["metrics"], fault_s2_window=fault_s2_window)
    else:
        opt = optimize_with_ga(
            order,
            fifo_ref=fifo["metrics"],
            pop_size=28,
            n_gen=30,
            fault_s2_window=fault_s2_window,
        )
    return {
        "fifo": fifo["metrics"],
        "optimized": opt["metrics"],
        "best_speed_mm_s": opt["best_speed_mm_s"],
        "cost_j": opt["cost_j"],
        "strategy": opt["strategy"],
        "sequence": opt["sequence"],
    }