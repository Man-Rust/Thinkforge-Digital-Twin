DEFAULT_WEIGHTS = {
    "makespan": 0.45,
    "energy": 0.30,
    "wait": 0.15,
    "downtime": 0.10,
}


def compute_cost(
    metrics: dict,
    baseline: dict,
    weights: dict[str, float] | None = None,
) -> float:
    """
    Normalized multi-objective cost function:
      J = alpha*(T/T0) + beta*(E/E0) + gamma*(W/W0) + delta*((D+1)/(D0+1))
    Baseline FIFO always scores 1.000; lower J means better performance.
    """
    w = weights or DEFAULT_WEIGHTS
    eps = 1.0
    return (
        w["makespan"] * (metrics["makespan_s"] / max(baseline["makespan_s"], eps))
        + w["energy"] * (metrics["energy_kwh"] / max(baseline["energy_kwh"], 1e-6))
        + w["wait"] * ((metrics["avg_wait_s"] + eps) / (baseline["avg_wait_s"] + eps))
        + w["downtime"] * ((metrics["downtime_s"] + eps) / (baseline["downtime_s"] + eps))
    )