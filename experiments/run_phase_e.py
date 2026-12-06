"""Run the final Phase E simulation experiments into a new results directory.

This runner intentionally does not import or call run_all_experiments.py, whose
historical output paths are fixed under experiments/results. A caller must
choose a path that does not already exist; the checked-in order file is read
only.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sim.factory import DEFAULT_ORDER_PATH, load_order
from optimizer.baselines import run_fifo, run_spt
from optimizer.ga_deap import optimize_with_ga
from optimizer.ortools_solver import optimize_with_ortools


REQUIRED_METRICS = (
    "throughput_pph",
    "makespan_s",
    "avg_wait_s",
    "utilization_pct",
    "s1_util_pct",
    "s2_util_pct",
    "s3_util_pct",
    "downtime_s",
    "energy_per_part_wh",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def elapsed_call(fn, *args, **kwargs):
    started = time.perf_counter()
    result = fn(*args, **kwargs)
    return result, round(time.perf_counter() - started, 4)


def current_revision() -> str | None:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True, stderr=subprocess.DEVNULL
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def metric_row(
    *, experiment_id: str, objective: str, scenario: str, method: str,
    seed: int, order_path: Path, order: list[str], config: dict,
    result: dict, baseline: dict, runtime_s: float,
) -> dict:
    metrics = result["metrics"]
    base = baseline["metrics"]
    row = {
        "experiment_id": experiment_id,
        "objective": objective,
        "scenario": scenario,
        "method": method,
        "seed": seed,
        "order_file": str(order_path.relative_to(ROOT)),
        "order_sha256": sha256(order_path),
        "part_count": len(order),
        "part_mix": json.dumps({part: order.count(part) for part in ("A", "B", "C")}, sort_keys=True),
        "configuration": json.dumps(config, sort_keys=True),
        "strategy": result.get("strategy", method),
        "solver_status": result.get("solver_status", "not_applicable"),
        "cost_j": result.get("cost_j", ""),
        "runtime_s": runtime_s,
    }
    row.update({key: metrics[key] for key in metrics})
    for key in REQUIRED_METRICS:
        row[f"baseline_{key}"] = base[key]
    row["throughput_delta_pct_vs_fifo"] = round(
        (metrics["throughput_pph"] - base["throughput_pph"]) / base["throughput_pph"] * 100, 3
    )
    row["makespan_reduction_pct_vs_fifo"] = round(
        (base["makespan_s"] - metrics["makespan_s"]) / base["makespan_s"] * 100, 3
    )
    row["waiting_time_reduction_pct_vs_fifo"] = round(
        (base["avg_wait_s"] - metrics["avg_wait_s"]) / max(base["avg_wait_s"], 1e-9) * 100, 3
    )
    row["utilization_delta_pp_vs_fifo"] = round(
        metrics["utilization_pct"] - base["utilization_pct"], 3
    )
    row["downtime_delta_s_vs_fifo"] = round(metrics["downtime_s"] - base["downtime_s"], 3)
    row["energy_per_part_reduction_pct_vs_fifo"] = round(
        (base["energy_per_part_wh"] - metrics["energy_per_part_wh"])
        / max(base["energy_per_part_wh"], 1e-9) * 100,
        3,
    )
    return row


def evaluate_scenario(order: list[str], order_path: Path, seed: int, label: str,
                      fault: tuple[float, float] | None, ga_population: int,
                      ga_generations: int) -> tuple[list[dict], list[float]]:
    objective = "Compare scheduling strategies on simulated cell throughput, flow time, utilization, downtime and energy per completed part."
    config = {
        "conveyor_speed_m_s": 0.35,
        "noise": False,
        "release_interval_s": None,
        "station_2_fault_window_s": list(fault) if fault else None,
        "ga_population": ga_population,
        "ga_generations": ga_generations,
        "ga_seed": seed,
        "ortools_solver_time_limit_s": 5.0,
    }

    fifo, fifo_runtime = elapsed_call(run_fifo, order, fault_s2_window=fault)
    outputs: list[tuple[dict, float]] = [(fifo, fifo_runtime)]
    spt, spt_runtime = elapsed_call(run_spt, order, fifo["metrics"], fault_s2_window=fault)
    outputs.append((spt, spt_runtime))
    ga, ga_runtime = elapsed_call(
        optimize_with_ga, order, fifo_ref=fifo["metrics"], pop_size=ga_population,
        n_gen=ga_generations, seed=seed, fault_s2_window=fault,
    )
    outputs.append((ga, ga_runtime))
    cp, cp_runtime = elapsed_call(
        optimize_with_ortools, order, fifo_ref=fifo["metrics"], fault_s2_window=fault,
    )
    outputs.append((cp, cp_runtime))

    rows = []
    experiment_id = "EXP05_S2_BREAKDOWN" if fault else label
    scenario = "S2 breakdown (2000–2600 simulated seconds)" if fault else "normal operation"
    for result, runtime in outputs:
        rows.append(metric_row(
            experiment_id=experiment_id,
            objective=objective,
            scenario=scenario,
            method=result["strategy"],
            seed=seed,
            order_path=order_path,
            order=order,
            config=config,
            result=result,
            baseline=fifo,
            runtime_s=runtime,
        ))
    return rows, ga.get("convergence", [])


def write_charts(results: pd.DataFrame, convergence: list[float], output_dir: Path) -> None:
    plt.style.use("seaborn-v0_8-whitegrid")
    normal = results[results["scenario"] == "normal operation"]
    breakdown = results[results["scenario"].str.startswith("S2 breakdown")]
    desired = ["FIFO (Baseline)", "SPT (Heuristic)", "DEAP Genetic Algorithm", "OR-Tools CP-SAT"]
    labels = ["FIFO", "SPT", "DEAP GA", "OR-Tools"]
    colors = ["#2563eb", "#0891b2", "#7c3aed", "#059669"]
    fig, axes = plt.subplots(1, 3, figsize=(13.5, 4.6), dpi=160)
    for ax, column, title in zip(
        axes,
        ("throughput_pph", "energy_per_part_wh", "avg_wait_s"),
        ("Throughput (parts/hour)", "Energy per part (Wh)", "Average queue wait (s)"),
    ):
        x = np.arange(len(desired))
        width = 0.36
        for frame, offset, legend in ((normal, -width / 2, "Normal"), (breakdown, width / 2, "S2 breakdown")):
            values = frame.set_index("strategy").loc[desired, column].astype(float).to_numpy()
            ax.bar(x + offset, values, width, label=legend, color=colors)
        ax.set_title(title)
        ax.set_xticks(x, labels, rotation=12)
        ax.legend(fontsize=8)
    fig.suptitle("Phase E simulation results — fixed 500-part order, seed 42")
    fig.tight_layout()
    fig.savefig(output_dir / "comparison_kpis.png")
    plt.close(fig)

    if convergence:
        fig, ax = plt.subplots(figsize=(7.4, 4.2), dpi=160)
        ax.plot(range(1, len(convergence) + 1), convergence, color="#6d28d9", marker=".")
        ax.set_title("DEAP GA best normalized objective by generation")
        ax.set_xlabel("Generation")
        ax.set_ylabel("Cost J (lower is better)")
        fig.tight_layout()
        fig.savefig(output_dir / "ga_convergence.png")
        plt.close(fig)


def write_summary(frame: pd.DataFrame, output_dir: Path, seed: int,
                  ga_population: int, ga_generations: int) -> None:
    cols = ["experiment_id", "scenario", "strategy", "throughput_pph", "makespan_s",
            "avg_wait_s", "utilization_pct", "downtime_s", "energy_per_part_wh",
            "throughput_delta_pct_vs_fifo", "energy_per_part_reduction_pct_vs_fifo"]
    report = [
        "# Phase E measured simulation results",
        "",
        "These rows are fresh outputs from `sim.factory` and the existing optimizer functions. They are software simulation results, not production measurements. The PLC safety proof is recorded separately by `run_phase_e_safety.py`; it is not a simulation KPI experiment.",
        "",
        f"- Seed: `{seed}`; order: `{Path(frame.iloc[0]['order_file']).as_posix()}`; part count: `{int(frame.iloc[0]['part_count'])}`.",
        f"- DEAP settings: population `{ga_population}`, generations `{ga_generations}`. OR-Tools uses the repository's 5 s CP-SAT time limit.",
        "- Baselines within each scenario use FIFO at 0.35 m/s. Deltas are calculated from that scenario's FIFO row.",
        "- No means or confidence intervals are implied; each strategy is a single fixed-seed run over the shared order.",
        "",
        "## Comparison table",
        "",
        frame[cols].to_markdown(index=False),
        "",
        "## Interpretation limits",
        "",
        "The reported utilization, waiting time, makespan, downtime and energy are outputs of this repository's deterministic SimPy model. The Station 2 fault is injected in simulated time from 2000 to 2600 seconds; the simulator records downtime only if a part reaches S2 while the configured window is active. Solver runtime is local wall-clock time and is recorded separately from simulated makespan.",
        "",
    ]
    (output_dir / "summary.md").write_text("\n".join(report), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, type=Path,
                        help="New path for this run; existing paths are refused to protect historic results.")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--ga-population", type=int, default=28)
    parser.add_argument("--ga-generations", type=int, default=30)
    args = parser.parse_args()

    output_dir = args.output_dir if args.output_dir.is_absolute() else ROOT / args.output_dir
    if output_dir.exists():
        parser.error(f"output directory already exists; refusing to overwrite: {output_dir}")
    if args.ga_population < 4 or args.ga_generations < 1:
        parser.error("GA population must be >= 4 and generations must be >= 1")

    order_path = DEFAULT_ORDER_PATH.resolve()
    if not order_path.is_file():
        parser.error(f"required shared order file does not exist: {order_path}")
    output_dir.mkdir(parents=True)
    order = load_order(order_path)
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    revision = current_revision()

    print("[1/2] Running the four normal-operation strategies…", flush=True)
    normal_rows, convergence = evaluate_scenario(
        order, order_path, args.seed, "EXP01_FIFO_BASELINE", None,
        args.ga_population, args.ga_generations,
    )
    for row in normal_rows:
        if row["strategy"] == "SPT (Heuristic)":
            row["experiment_id"] = "EXP02_SPT"
        elif row["strategy"] == "DEAP Genetic Algorithm":
            row["experiment_id"] = "EXP03_DEAP_GA"
        elif row["strategy"] == "OR-Tools CP-SAT":
            row["experiment_id"] = "EXP04_ORTOOLS_CP_SAT"

    print("[2/2] Running normal-vs-breakdown comparison…", flush=True)
    fault_rows, _ = evaluate_scenario(
        order, order_path, args.seed, "EXP05_S2_BREAKDOWN", (2000.0, 2600.0),
        args.ga_population, args.ga_generations,
    )
    results = pd.DataFrame(normal_rows + fault_rows)
    results.to_csv(output_dir / "experiments_1_to_5.csv", index=False)
    for experiment_id in ("EXP01_FIFO_BASELINE", "EXP02_SPT", "EXP03_DEAP_GA", "EXP04_ORTOOLS_CP_SAT", "EXP05_S2_BREAKDOWN"):
        results[results["experiment_id"] == experiment_id].to_csv(
            output_dir / f"{experiment_id.lower()}.csv", index=False
        )
    write_charts(results, convergence, output_dir)
    write_summary(results, output_dir, args.seed, args.ga_population, args.ga_generations)
    manifest = {
        "started_utc": started,
        "finished_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git_revision": revision,
        "seed": args.seed,
        "order_path": str(order_path.relative_to(ROOT)),
        "order_sha256": sha256(order_path),
        "order_count": len(order),
        "ga_population": args.ga_population,
        "ga_generations": args.ga_generations,
        "source": "sim.factory, optimizer.baselines, optimizer.ga_deap, optimizer.ortools_solver",
        "results_classification": "deterministic software simulation; not plant production data",
    }
    (output_dir / "run_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Results saved to: {output_dir}")
    print(results[["experiment_id", "scenario", "strategy", "throughput_pph", "makespan_s",
                   "avg_wait_s", "utilization_pct", "downtime_s", "energy_per_part_wh",
                   "throughput_delta_pct_vs_fifo", "energy_per_part_reduction_pct_vs_fifo"]].to_string(index=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
