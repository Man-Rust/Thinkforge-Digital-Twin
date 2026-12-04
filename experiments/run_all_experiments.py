cat << 'EOF' > experiments/run_all_experiments.py
from pathlib import Path
import time
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from sim.factory import generate_order, load_order, run_simulation
from optimizer.baselines import run_fifo, run_spt
from optimizer.ga_deap import optimize_with_ga
from optimizer.ortools_solver import optimize_with_ortools

RESULTS_DIR = Path(__file__).resolve().parent / "results"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)


def timed_call(fn, *args, **kwargs) -> tuple[dict, float]:
    t0 = time.perf_counter()
    res = fn(*args, **kwargs)
    return res, round(time.perf_counter() - t0, 4)


def exp1_baseline_characterization(seeds=(42, 43, 44, 45, 46)) -> pd.DataFrame:
    rows = []
    for s in seeds:
        order = generate_order(500, seed=s)
        fifo = run_fifo(order)
        spt = run_spt(order, fifo["metrics"])
        for res in (fifo, spt):
            rows.append({"seed": s, "strategy": res["strategy"], "cost_j": res["cost_j"], **res["metrics"]})
    df = pd.DataFrame(rows)
    summary = df.groupby("strategy")[["throughput_pph", "avg_wait_s", "energy_per_part_wh", "cost_j"]].agg(["mean", "std"]).round(2)
    df.to_csv(RESULTS_DIR / "exp1_baselines_raw.csv", index=False)
    return summary


def exp2_twin_validation(order: list[str], opt_res: dict, seeds=(101, 102, 103, 104, 105)) -> pd.DataFrame:
    pred = opt_res["metrics"]
    speed = opt_res["best_speed_mm_s"] / 1000.0
    pacing = opt_res["best_params"]["release_interval_s"]
    seq = opt_res["sequence"]

    rows = []
    for s in seeds:
        actual = run_simulation(seq, conveyor_speed_m_s=speed, release_interval_s=pacing, noise=True, seed=s)
        rows.append({
            "seed": s,
            "pred_throughput": pred["throughput_pph"],
            "actual_throughput": actual["throughput_pph"],
            "err_throughput_pct": round(abs(actual["throughput_pph"] - pred["throughput_pph"]) / actual["throughput_pph"] * 100, 3),
            "pred_energy_kwh": pred["energy_kwh"],
            "actual_energy_kwh": actual["energy_kwh"],
            "err_energy_pct": round(abs(actual["energy_kwh"] - pred["energy_kwh"]) / actual["energy_kwh"] * 100, 3),
            "pred_makespan_s": pred["makespan_s"],
            "actual_makespan_s": actual["makespan_s"],
            "err_makespan_pct": round(abs(actual["makespan_s"] - pred["makespan_s"]) / actual["makespan_s"] * 100, 3),
        })
    df = pd.DataFrame(rows)
    df.to_csv(RESULTS_DIR / "exp2_twin_validation.csv", index=False)
    return df


def exp3_solver_benchmark(order: list[str]) -> tuple[pd.DataFrame, list[float]]:
    scenarios = [
        ("Normal Operation", None),
        ("Station 2 Breakdown (600s)", (2000.0, 2600.0)),
    ]
    rows = []
    normal_convergence = []

    for label, fault in scenarios:
        fifo, t_fifo = timed_call(run_fifo, order, fault_s2_window=fault)
        spt, t_spt = timed_call(run_spt, order, fifo["metrics"], fault_s2_window=fault)
        ga, t_ga = timed_call(
            optimize_with_ga, order, fifo_ref=fifo["metrics"], pop_size=36, n_gen=40, seed=42, fault_s2_window=fault
        )
        cp, t_cp = timed_call(optimize_with_ortools, order, fifo_ref=fifo["metrics"], fault_s2_window=fault)

        if fault is None:
            normal_convergence = ga["convergence"]

        for r, rt in ((fifo, t_fifo), (spt, t_spt), (ga, t_ga), (cp, t_cp)):
            rows.append({
                "scenario": label,
                "strategy": r["strategy"],
                "cost_j": r["cost_j"],
                "runtime_s": rt,
                **r["metrics"],
            })

    df = pd.DataFrame(rows)
    df.to_csv(RESULTS_DIR / "exp3_solver_benchmark.csv", index=False)
    return df, normal_convergence


def exp5_demand_surge() -> pd.DataFrame:
    rows = []
    for n_parts in (300, 500):
        order = generate_order(n_parts, seed=42)
        fifo = run_fifo(order)
        ga = optimize_with_ga(order, fifo_ref=fifo["metrics"], pop_size=30, n_gen=35, seed=42)
        rows.append({
            "order_size": n_parts,
            "fifo_throughput": fifo["metrics"]["throughput_pph"],
            "ga_throughput": ga["metrics"]["throughput_pph"],
            "throughput_gain_pct": round((ga["metrics"]["throughput_pph"] - fifo["metrics"]["throughput_pph"]) / fifo["metrics"]["throughput_pph"] * 100, 2),
            "fifo_energy_wh": fifo["metrics"]["energy_per_part_wh"],
            "ga_energy_wh": ga["metrics"]["energy_per_part_wh"],
            "energy_saved_pct": round((fifo["metrics"]["energy_per_part_wh"] - ga["metrics"]["energy_per_part_wh"]) / fifo["metrics"]["energy_per_part_wh"] * 100, 2),
            "ga_wait_s": ga["metrics"]["avg_wait_s"],
            "plc_speed_mm_s": ga["best_speed_mm_s"],
        })
    df = pd.DataFrame(rows)
    df.to_csv(RESULTS_DIR / "exp5_demand_surge.csv", index=False)
    return df


def generate_plots(bench_df: pd.DataFrame, convergence: list[float], val_df: pd.DataFrame):
    plt.style.use("seaborn-v0_8-whitegrid")

    fig, ax = plt.subplots(figsize=(7, 4), dpi=150)
    ax.plot(range(1, len(convergence) + 1), convergence, color="#2563eb", linewidth=2.2, marker="o", markersize=4)
    ax.set_title("DEAP Genetic Algorithm Convergence (500-Part Order)", fontsize=12, fontweight="bold")
    ax.set_xlabel("Generation")
    ax.set_ylabel("Best Normalized Multi-Objective Cost (J)")
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / "plot_ga_convergence.png")
    plt.close(fig)

    fig, axes = plt.subplots(1, 3, figsize=(14, 4.5), dpi=150)
    metrics_cfg = [
        ("throughput_pph", "Throughput (parts/hr)"),
        ("energy_per_part_wh", "Energy per Part (Wh)"),
        ("avg_wait_s", "Avg Queue Wait (s)"),
    ]
    strategies = ["FIFO (Baseline)", "SPT (Heuristic)", "OR-Tools CP-SAT", "DEAP Genetic Algorithm"]
    short_labels = ["FIFO", "SPT", "OR-Tools", "DEAP GA"]
    x = np.arange(len(strategies))
    width = 0.36

    norm = bench_df[bench_df["scenario"] == "Normal Operation"].set_index("strategy").loc[strategies]
    fault = bench_df[bench_df["scenario"] != "Normal Operation"].set_index("strategy").loc[strategies]

    for ax, (col, title) in zip(axes, metrics_cfg):
        ax.bar(x - width / 2, norm[col], width, label="Normal", color="#2563eb")
        ax.bar(x + width / 2, fault[col], width, label="S2 Breakdown", color="#dc2626")
        ax.set_title(title, fontsize=11, fontweight="bold")
        ax.set_xticks(x)
        ax.set_xticklabels(short_labels, rotation=15)
        ax.legend(fontsize=8)

    fig.suptitle("ThinkForge Solver Benchmark: Conventional vs. AI Optimization", fontsize=13, fontweight="bold")
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / "plot_solver_benchmark.png")
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(7, 4), dpi=150)
    err_cols = ["err_throughput_pct", "err_energy_pct", "err_makespan_pct"]
    err_means = [val_df[c].mean() for c in err_cols]
    err_stds = [val_df[c].std() for c in err_cols]
    ax.bar(["Throughput", "Total Energy", "Makespan"], err_means, yerr=err_stds, capsize=5, color=["#059669", "#0284c7", "#7c3aed"])
    ax.axhline(5.0, color="#dc2626", linestyle="--", linewidth=1.5, label="5% Engineering Threshold")
    ax.set_ylabel("Mean Absolute Percentage Error (%)")
    ax.set_title("Digital Twin Validation Error vs. Stochastic Virtual Cell (5 Seeds)", fontsize=11, fontweight="bold")
    ax.set_ylim(0, max(5.5, max(err_means) + 1.5))
    ax.legend()
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / "plot_twin_validation.png")
    plt.close(fig)


def main():
    order = load_order()
    print("[1/4] Running Experiment 1: Multi-Seed Baseline Characterization...")
    exp1 = exp1_baseline_characterization()
    print(exp1, "\n")

    print("[2/4] Running Experiment 3: 4-Solver Benchmark (Normal + Breakdown)...")
    bench_df, convergence = exp3_solver_benchmark(order)
    print(bench_df[["scenario", "strategy", "cost_j", "runtime_s", "throughput_pph", "avg_wait_s", "energy_per_part_wh", "max_queue"]], "\n")

    print("[3/4] Running Experiment 2: Digital Twin Accuracy Validation (5 Seeds)...")
    fifo_normal = run_fifo(order)
    ga_normal = optimize_with_ga(order, fifo_ref=fifo_normal["metrics"], pop_size=36, n_gen=40, seed=42)
    val_df = exp2_twin_validation(order, ga_normal)
    print(val_df[["seed", "err_throughput_pct", "err_energy_pct", "err_makespan_pct"]], "\n")

    print("[4/4] Running Experiment 5 (Bonus): Demand Surge (300 vs 500 Parts)...")
    surge_df = exp5_demand_surge()
    print(surge_df, "\n")

    generate_plots(bench_df, convergence, val_df)

    summary_md = RESULTS_DIR / "summary.md"
    summary_md.write_text(
        "# ThinkForge Experimental Validation Summary\n\n"
        "## Experiment 3: Solver Benchmark\n\n"
        + bench_df[["scenario", "strategy", "cost_j", "runtime_s", "throughput_pph", "avg_wait_s", "max_queue", "energy_per_part_wh"]].to_markdown(index=False)
        + "\n\n## Experiment 2: Digital Twin Prediction Error (Mean over 5 Seeds)\n\n"
        + f"- **Throughput Error:** {val_df['err_throughput_pct'].mean():.2f}%\n"
        + f"- **Energy Error:** {val_df['err_energy_pct'].mean():.2f}%\n"
        + f"- **Makespan Error:** {val_df['err_makespan_pct'].mean():.2f}%\n\n"
        + "## Experiment 4: Closed-Loop Safety & Recovery\n\n"
        + "_Executed jointly on Master Demo Host once OpenPLC Runtime (`plc/`), Bridge (`bridge/`), and HMI (`dashboard/`) are merged._\n\n"
        + "## Experiment 5 (Bonus): Demand Surge Adaptation\n\n"
        + surge_df.to_markdown(index=False)
        + "\n"
    )
    print(f"All CSVs, PNG plots, and summary.md saved to: {RESULTS_DIR}")


if __name__ == "__main__":
    main()
EOF