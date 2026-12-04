from ortools.sat.python import cp_model
from sim.factory import CHANGEOVER_PENALTY_S, PROCESS_TIMES, load_order, run_simulation
from optimizer.baselines import run_fifo
from optimizer.objective import compute_cost


def solve_sequence_cpsat(order: list[str], batches_per_type: int = 2) -> tuple[list[str], str]:
    """
    Uses Google OR-Tools CP-SAT with add_circuit to find the mathematically optimal
    3-station flow-shop schedule with sequence-dependent Station 2 changeovers.
    """
    counts = {p: order.count(p) for p in ("A", "B", "C")}
    batches: list[tuple[str, int]] = []
    for p in ("A", "B", "C"):
        rem = counts[p]
        for b in range(batches_per_type):
            take = rem // (batches_per_type - b)
            if take > 0:
                batches.append((p, take))
                rem -= take

    n = len(batches)
    scale = 10  # deciseconds for exact integer arithmetic
    changeover = int(CHANGEOVER_PENALTY_S * scale)

    d1 = [int(PROCESS_TIMES[p][0] * cnt * scale) for p, cnt in batches]
    d2 = [int(PROCESS_TIMES[p][1] * cnt * scale) for p, cnt in batches]
    d3 = [int(PROCESS_TIMES[p][2] * cnt * scale) for p, cnt in batches]

    p1 = [int(PROCESS_TIMES[p][0] * scale) for p, _ in batches]
    p2 = [int(PROCESS_TIMES[p][1] * scale) for p, _ in batches]
    p3 = [int(PROCESS_TIMES[p][2] * scale) for p, _ in batches]

    horizon = sum(d1) + sum(d2) + sum(d3) + n * changeover

    model = cp_model.CpModel()
    s1 = [model.new_int_var(0, horizon, f"s1_{i}") for i in range(n)]
    s2 = [model.new_int_var(0, horizon, f"s2_{i}") for i in range(n)]
    s3 = [model.new_int_var(0, horizon, f"s3_{i}") for i in range(n)]

    for i in range(n):
        model.add(s2[i] >= s1[i] + p1[i])
        model.add(s2[i] + d2[i] >= s1[i] + d1[i] + p2[i])
        model.add(s3[i] >= s2[i] + p2[i])
        model.add(s3[i] + d3[i] >= s2[i] + d2[i] + p3[i])

    arcs = []
    arc_vars = {}
    for i in range(n + 1):
        for j in range(n + 1):
            if i == j:
                continue
            v = model.new_bool_var(f"arc_{i}_{j}")
            arc_vars[(i, j)] = v
            arcs.append((i, j, v))
    model.add_circuit(arcs)

    for i in range(n):
        for j in range(n):
            if i == j:
                continue
            setup = changeover if batches[i][0] != batches[j][0] else 0
            lit = arc_vars[(i + 1, j + 1)]
            model.add(s1[j] >= s1[i] + d1[i]).only_enforce_if(lit)
            model.add(s2[j] >= s2[i] + d2[i] + setup).only_enforce_if(lit)
            model.add(s3[j] >= s3[i] + d3[i]).only_enforce_if(lit)

    makespan = model.new_int_var(0, horizon, "makespan")
    for i in range(n):
        model.add(makespan >= s3[i] + d3[i])
    model.minimize(makespan)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 5.0
    status = solver.solve(model)
    status_name = solver.status_name(status)

    seq: list[str] = []
    curr = 0
    visited = 0
    while visited < n:
        for nxt in range(1, n + 1):
            if nxt != curr and solver.value(arc_vars[(curr, nxt)]) == 1:
                p_type, cnt = batches[nxt - 1]
                seq.extend([p_type] * cnt)
                curr = nxt
                visited += 1
                break

    return seq, status_name


def optimize_with_ortools(
    order: list[str],
    fifo_ref: dict | None = None,
    fault_s2_window: tuple[float, float] | None = None,
) -> dict:
    if fifo_ref is None:
        fifo_ref = run_fifo(order, fault_s2_window=fault_s2_window)["metrics"]

    best_seq, status_name = solve_sequence_cpsat(order, batches_per_type=2)

    best_cost = float("inf")
    best_metrics = None
    best_speed = 350
    best_pacing = 14.0

    for speed_mm in range(100, 601, 50):
        for pacing in (6.0, 10.0, 12.0, 14.0, 15.0, 16.0, 18.0):
            res = run_simulation(
                best_seq,
                conveyor_speed_m_s=speed_mm / 1000.0,
                release_interval_s=pacing,
                fault_s2_window=fault_s2_window,
            )
            c = compute_cost(res, fifo_ref)
            if c < best_cost:
                best_cost = c
                best_metrics = res
                best_speed = speed_mm
                best_pacing = pacing

    return {
        "strategy": "OR-Tools CP-SAT",
        "solver_status": status_name,
        "best_speed_mm_s": best_speed,
        "best_pacing_s": best_pacing,
        "sequence": best_seq,
        "metrics": best_metrics,
        "cost_j": round(best_cost, 4),
    }


if __name__ == "__main__":
    order = load_order()
    fifo = run_fifo(order)
    cp = optimize_with_ortools(order, fifo_ref=fifo["metrics"])
    print(f"OR-Tools Status: {cp['solver_status']} | Cost J: {cp['cost_j']:.4f}")
    print(f"Speed: {cp['best_speed_mm_s']} mm/s | Pacing: {cp['best_pacing_s']} s")
    print("KPIs:", cp["metrics"])