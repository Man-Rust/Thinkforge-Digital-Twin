from itertools import permutations
import random
from deap import base, creator, tools
from sim.factory import load_order, run_simulation
from optimizer.baselines import run_fifo, run_spt
from optimizer.objective import compute_cost

TYPE_PERMS = list(permutations(["A", "B", "C"]))


def build_sequence(counts: dict[str, int], perm_idx: int, n_cycles: int) -> list[str]:
    """Builds a valid permutation of the exact part counts using perm_idx and n_cycles."""
    perm = TYPE_PERMS[int(perm_idx) % len(TYPE_PERMS)]
    cycles = max(1, int(n_cycles))
    rem = dict(counts)
    seq: list[str] = []

    for c in range(cycles):
        left = cycles - c
        for p in perm:
            take = rem[p] // left
            seq.extend([p] * take)
            rem[p] -= take
    return seq


def optimize_with_ga(
    order: list[str],
    fifo_ref: dict | None = None,
    pop_size: int = 36,
    n_gen: int = 40,
    seed: int = 42,
    fault_s2_window: tuple[float, float] | None = None,
) -> dict:
    rng = random.Random(seed)
    if fifo_ref is None:
        fifo_ref = run_fifo(order, fault_s2_window=fault_s2_window)["metrics"]

    counts = {p: order.count(p) for p in ("A", "B", "C")}

    if not hasattr(creator, "FitnessMin"):
        creator.create("FitnessMin", base.Fitness, weights=(-1.0,))
    if not hasattr(creator, "Individual"):
        creator.create("Individual", list, fitness=creator.FitnessMin)

    toolbox = base.Toolbox()

    def make_ind():
        return creator.Individual([
            rng.randint(0, len(TYPE_PERMS) - 1),   # Gene 0: type order permutation
            rng.randint(1, 8),                     # Gene 1: batch cycles
            rng.randint(100, 600),                 # Gene 2: conveyor speed (mm/s, PLC bounds)
            round(rng.uniform(3.0, 20.0), 2),      # Gene 3: release interval (s)
        ])

    def eval_ind(ind):
        seq = build_sequence(counts, ind[0], ind[1])
        res = run_simulation(
            seq,
            conveyor_speed_m_s=ind[2] / 1000.0,
            release_interval_s=ind[3],
            fault_s2_window=fault_s2_window,
        )
        return (compute_cost(res, fifo_ref),)

    def mate_ind(ind1, ind2):
        # Uniform crossover on discrete genes, blend on continuous genes
        if rng.random() < 0.5:
            ind1[0], ind2[0] = ind2[0], ind1[0]
        if rng.random() < 0.5:
            ind1[1], ind2[1] = ind2[1], ind1[1]

        alpha = rng.uniform(0.2, 0.8)
        s1 = int(round(alpha * ind1[2] + (1 - alpha) * ind2[2]))
        s2 = int(round((1 - alpha) * ind1[2] + alpha * ind2[2]))
        ind1[2] = max(100, min(600, s1))
        ind2[2] = max(100, min(600, s2))

        p1 = round(alpha * ind1[3] + (1 - alpha) * ind2[3], 2)
        p2 = round((1 - alpha) * ind1[3] + alpha * ind2[3], 2)
        ind1[3] = max(3.0, min(20.0, p1))
        ind2[3] = max(3.0, min(20.0, p2))
        return ind1, ind2

    def mutate_ind(ind):
        if rng.random() < 0.35:
            ind[0] = rng.randint(0, len(TYPE_PERMS) - 1)
        if rng.random() < 0.35:
            ind[1] = max(1, min(8, ind[1] + rng.choice([-1, 1])))
        if rng.random() < 0.60:
            ind[2] = max(100, min(600, ind[2] + rng.randint(-45, 45)))
        if rng.random() < 0.60:
            ind[3] = round(max(3.0, min(20.0, ind[3] + rng.uniform(-2.0, 2.0))), 2)
        return (ind,)

    toolbox.register("individual", make_ind)
    toolbox.register("population", tools.initRepeat, list, toolbox.individual)
    toolbox.register("evaluate", eval_ind)
    toolbox.register("mate", mate_ind)
    toolbox.register("mutate", mutate_ind)
    toolbox.register("select", tools.selTournament, tournsize=3)

    pop = toolbox.population(n=pop_size)
    convergence: list[float] = []

    for _ in range(n_gen):
        for ind in pop:
            if not ind.fitness.valid:
                ind.fitness.values = toolbox.evaluate(ind)

        best_gen = tools.selBest(pop, 1)[0]
        convergence.append(round(best_gen.fitness.values[0], 5))

        elites = [toolbox.clone(e) for e in tools.selBest(pop, 2)]
        offspring = [toolbox.clone(i) for i in toolbox.select(pop, pop_size - 2)]

        for c1, c2 in zip(offspring[::2], offspring[1::2]):
            if rng.random() < 0.75:
                toolbox.mate(c1, c2)
                del c1.fitness.values, c2.fitness.values
        for mutant in offspring:
            if rng.random() < 0.35:
                toolbox.mutate(mutant)
                del mutant.fitness.values

        pop = elites + offspring

    for ind in pop:
        if not ind.fitness.valid:
            ind.fitness.values = toolbox.evaluate(ind)

    best = tools.selBest(pop, 1)[0]
    best_seq = build_sequence(counts, best[0], best[1])
    best_metrics = run_simulation(
        best_seq,
        conveyor_speed_m_s=best[2] / 1000.0,
        release_interval_s=best[3],
        fault_s2_window=fault_s2_window,
    )

    return {
        "strategy": "DEAP Genetic Algorithm",
        "best_params": {
            "type_order": TYPE_PERMS[best[0]],
            "n_cycles": int(best[1]),
            "speed_mm_s": int(best[2]),
            "release_interval_s": float(best[3]),
        },
        "best_speed_mm_s": int(best[2]),
        "sequence": best_seq,
        "metrics": best_metrics,
        "cost_j": round(best.fitness.values[0], 4),
        "convergence": convergence,
    }


if __name__ == "__main__":
    order = load_order()
    fifo = run_fifo(order)
    spt = run_spt(order, fifo["metrics"])
    ga = optimize_with_ga(order, fifo_ref=fifo["metrics"])

    print(f"FIFO | Cost J: {fifo['cost_j']:.4f} | {fifo['metrics']}")
    print(f"SPT  | Cost J: {spt['cost_j']:.4f} | {spt['metrics']}")
    print(f"GA   | Cost J: {ga['cost_j']:.4f} | Params: {ga['best_params']}")
    print(f"     | KPIs  : {ga['metrics']}")