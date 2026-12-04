
from pathlib import Path

import streamlit as st
import pandas as pd
import plotly.express as px

from sim.factory import generate_order, load_order, run_simulation
from optimizer import run_optimizer
from bridge.plc_bridge import PLCBridge
from data.db import (
    init_db,
    log_event,
    log_optimizer_run,
    get_telemetry_history,
    get_recent_events,
)


# ==================================================
# CONFIGURATION
# ==================================================

ROOT = Path(__file__).resolve().parents[1]
init_db()
RESULTS = ROOT / "experiments" / "results"

st.set_page_config(
    page_title="ThinkForge Digital Twin",
    page_icon="🏭",
    layout="wide"
)


# ==================================================
# DATA LOADING
# ==================================================

def load_csv(filename):
    path = RESULTS / filename

    if path.exists():
        return pd.read_csv(path)

    return pd.DataFrame()


exp1 = load_csv("exp1_baselines_raw.csv")
exp2 = load_csv("exp2_twin_validation.csv")
exp3 = load_csv("exp3_solver_benchmark.csv")
exp4 = load_csv("exp5_demand_surge.csv")


# ==================================================
# HEADER
# ==================================================

st.title("🏭 ThinkForge Digital Twin")

st.caption(
    "AI-powered Smart Manufacturing | "
    "Simulation | Optimization | Energy Analytics"
)

st.divider()


# ==================================================
# SIDEBAR NAVIGATION
# ==================================================

st.sidebar.title("Control Panel")
st.sidebar.info("ThinkForge Manufacturing System")

page = st.sidebar.radio(
    "Select Dashboard",
    [
        "Overview",
        "Live Simulation",
        "PLC Control",
        "Optimization",
        "Experiments",
        "Twin Validation"
    ]
)


# ==================================================
# OVERVIEW
# ==================================================

if page == "Overview":

    st.header("Factory Performance Overview")

    if not exp3.empty:

        normal = exp3[
            exp3["scenario"] == "Normal Operation"
        ]

        fifo = normal[
            normal["strategy"] == "FIFO (Baseline)"
        ]

        ga = normal[
            normal["strategy"] == "DEAP Genetic Algorithm"
        ]

        if not fifo.empty and not ga.empty:

            f = fifo.iloc[0]
            g = ga.iloc[0]

            c1, c2, c3, c4 = st.columns(4)

            c1.metric(
                "FIFO Throughput",
                f"{f['throughput_pph']:.2f} parts/hr"
            )

            c2.metric(
                "GA Throughput",
                f"{g['throughput_pph']:.2f} parts/hr",
                f"{g['throughput_pph'] - f['throughput_pph']:.2f}"
            )

            c3.metric(
                "FIFO Energy / Part",
                f"{f['energy_per_part_wh']:.2f} Wh"
            )

            c4.metric(
                "GA Energy / Part",
                f"{g['energy_per_part_wh']:.2f} Wh"
            )

    st.divider()

    st.subheader("Manufacturing System Architecture")

    st.markdown("""
    **Three-Station Production Line**

    - Station 1: Initial Processing
    - Station 2: Bottleneck Processing and Changeover
    - Station 3: Inspection and Sorting

    **Optimization Algorithms**

    - FIFO: First In First Out
    - SPT: Shortest Processing Time
    - DEAP: Genetic Algorithm
    - OR-Tools: CP-SAT Optimization
    """)

    if not exp3.empty:

        st.subheader("Solver Performance")

        fig = px.bar(
            exp3,
            x="strategy",
            y="throughput_pph",
            color="scenario",
            barmode="group",
            title="Throughput Comparison"
        )

        st.plotly_chart(fig, use_container_width=True)


# ==================================================
# LIVE SIMULATION
# ==================================================

elif page == "Live Simulation":

    st.header("Interactive Factory Simulation")

    st.write(
        "Configure the manufacturing line "
        "and run a Digital Twin simulation."
    )

    col1, col2 = st.columns(2)

    with col1:

        parts = st.slider(
            "Number of Parts",
            100,
            500,
            500,
            step=50
        )

        speed = st.slider(
            "Conveyor Speed (m/s)",
            0.10,
            0.60,
            0.35,
            step=0.05
        )

    with col2:

        seed = st.number_input(
            "Random Seed",
            min_value=1,
            max_value=10000,
            value=42
        )

        noise = st.checkbox(
            "Enable stochastic noise",
            value=False
        )

        breakdown = st.checkbox(
            "Simulate Station 2 Breakdown",
            value=False
        )

    if st.button("▶ Run Factory Simulation"):

        with st.spinner("Running Digital Twin..."):

            order = generate_order(
                parts,
                seed=int(seed)
            )

            fault = (
                (2000.0, 2600.0)
                if breakdown else None
            )

            result = run_simulation(
                order,
                conveyor_speed_m_s=speed,
                noise=noise,
                seed=int(seed),
                fault_s2_window=fault
            )

        st.success("Simulation completed!")

        st.subheader("Simulation Results")

        c1, c2, c3 = st.columns(3)

        c1.metric(
            "Throughput",
            f"{result['throughput_pph']} parts/hr"
        )

        c2.metric(
            "Energy Consumption",
            f"{result['energy_kwh']} kWh"
        )

        c3.metric(
            "Makespan",
            f"{result['makespan_s']} seconds"
        )

        c4, c5, c6 = st.columns(3)

        c4.metric(
            "Average Waiting",
            f"{result['avg_wait_s']} seconds"
        )

        c5.metric(
            "Machine Utilization",
            f"{result['utilization_pct']}%"
        )

        c6.metric(
            "Maximum Queue",
            result["max_queue"]
        )

        st.json(result)


# ==================================================
# PLC CONTROL CENTER
# ==================================================

elif page == "PLC Control":

    st.header("PLC Control Center")

    st.caption(
        "Modbus TCP | Mock PLC | Digital Twin Integration"
    )

    # ----------------------------------------------
    # PLC CONNECTION HELPER
    # ----------------------------------------------

    def plc_execute(action):

        plc = PLCBridge()

        try:
            return action(plc)

        finally:
            plc.close()

    # ----------------------------------------------
    # READ PLC STATUS
    # ----------------------------------------------

    def read_plc_status(plc):

        return {
            "System Start": plc.read_coil("System_Start"),
            "Conveyor Run": plc.read_coil("Conveyor_Run"),
            "Emergency Stop": plc.read_coil("E_Stop"),
            "Station 2 Fault": plc.read_coil("Fault_S2"),
            "AI Apply Command": plc.read_coil("AI_Apply_Cmd"),
            "AI Speed Rejected": plc.read_coil("AI_Speed_Rejected"),

            "Proposed Speed": plc.read_register(
                "AI_Proposed_Speed"
            ),

            "Active Speed": plc.read_register(
                "Active_Speed"
            ),

            "Production Count": plc.read_register(
                "Production_Count"
            )
        }

    # ==============================================
    # SYSTEM CONTROLS
    # ==============================================

    st.subheader("System Controls")

    c1, c2, c3 = st.columns(3)

    if c1.button("START SYSTEM", use_container_width=True):
        try:
            def start_system(plc):
                if plc.read_coil("E_Stop"):
                    raise RuntimeError("Emergency Stop is active. Clear E-Stop before starting.")
                if plc.read_coil("Fault_S2"):
                    raise RuntimeError("Station 2 Fault is active. Clear fault before starting.")
                plc.write_coil("System_Start", True)

            plc_execute(start_system)
            st.success("System_Start sent to PLC.")
        except Exception as error:
            st.error(str(error))

    if c2.button("STOP SYSTEM", use_container_width=True):
        try:
            # Only clear System_Start; PLC owns Conveyor_Run
            plc_execute(lambda plc: plc.write_coil("System_Start", False))
            st.warning("System_Start cleared. PLC halted conveyor.")
        except Exception as error:
            st.error(str(error))

    if c3.button("EMERGENCY STOP", use_container_width=True, type="primary"):
        try:
            def emergency_stop(plc):
                plc.write_coil("E_Stop", True)
                plc.write_coil("System_Start", False)

            plc_execute(emergency_stop)
            st.error("Emergency Stop activated. PLC safety interlock engaged.")
        except Exception as error:
            st.error(str(error))

    # ==============================================
    # SAFETY AND FAULT CONTROLS
    # ==============================================

    st.divider()
    st.subheader("Safety and Fault Controls")

    c1, c2, c3 = st.columns(3)

    if c1.button("RESET E-STOP", use_container_width=True):
        try:
            plc_execute(lambda plc: plc.write_coil("E_Stop", False))
            st.success("E-Stop cleared. Click START SYSTEM to resume.")
        except Exception as error:
            st.error(str(error))

    if c2.button("INJECT STATION 2 FAULT", use_container_width=True):
        try:
            plc_execute(lambda plc: plc.write_coil("Fault_S2", True))
            st.warning("Station 2 Fault injected. PLC interlock engaged.")
        except Exception as error:
            st.error(str(error))

    if c3.button("CLEAR STATION 2 FAULT", use_container_width=True):
        try:
            plc_execute(lambda plc: plc.write_coil("Fault_S2", False))
            st.success("Station 2 Fault cleared.")
        except Exception as error:
            st.error(str(error))

    # ==============================================
    # AI SPEED CONTROL & EXP 4 SAFETY PROOF
    # ==============================================

    st.divider()
    st.subheader("AI Conveyor Speed Control (PLC-Validated)")

    proposed_speed = st.number_input(
        "AI Proposed Speed (mm/s) — Safe PLC range: 100–600 mm/s",
        min_value=50,
        max_value=1200,
        value=350,
        step=10,
    )

    sc1, sc2 = st.columns(2)

    if sc1.button("SEND AI SPEED TO PLC", use_container_width=True):
        try:
            res = plc_execute(lambda plc: plc.propose_ai_speed(int(proposed_speed)))
            if res["rejected"]:
                st.error(
                    f"PLC REJECTED {res['proposed_speed_mm_s']} mm/s! "
                    f"AI_Speed_Rejected=TRUE | Safe Active_Speed preserved at {res['active_speed_mm_s']} mm/s."
                )
            else:
                st.success(
                    f"PLC ACCEPTED speed! Active_Speed updated to {res['active_speed_mm_s']} mm/s."
                )
        except Exception as error:
            st.error(str(error))

    if sc2.button("TEST UNSAFE 900 mm/s (EXP 4 PROOF)", use_container_width=True, type="primary"):
        try:
            res = plc_execute(lambda plc: plc.propose_ai_speed(900))
            if res["rejected"]:
                st.error(
                    f"SAFETY PROOF PASSED: PLC REJECTED unsafe 900 mm/s command! "
                    f"Active_Speed safely preserved at {res['active_speed_mm_s']} mm/s."
                )
            else:
                st.warning(
                    f"UNEXPECTED: PLC accepted 900 mm/s (Active_Speed={res['active_speed_mm_s']}). Check PLC interlock!"
                )
        except Exception as error:
            st.error(str(error))

    # ==============================================
    # PLC-CONTROLLED DIGITAL TWIN
    # ==============================================

    st.divider()
    st.subheader("PLC-Controlled Digital Twin")

    def execute_plc_simulation(plc):
        state = plc.read_all_state()

        if state["e_stop"]:
            raise RuntimeError("BLOCKED by PLC: Emergency Stop is active.")
        if state["fault_s2"]:
            raise RuntimeError("BLOCKED by PLC: Station 2 Fault interlock is active.")
        if not state["conveyor_run"]:
            raise RuntimeError("BLOCKED by PLC: Conveyor_Run is FALSE. Click START SYSTEM first.")

        speed_mm_s = state["active_speed_mm_s"]
        speed_m_s = speed_mm_s / 1000.0
        order = load_order()

        result = run_simulation(
            order=order,
            conveyor_speed_m_s=speed_m_s,
            noise=False,
            fault_s2_window=None,
        )

        # Emit 5 real-time rising edges on coil 10 so PLC increments Production_Count authentically
        for _ in range(5):
            plc.pulse_part_exit()

        new_count = plc.read_register("Production_Count")
        log_event(
            "HMI_TWIN_RUN",
            f"Executed 500-part twin at PLC Active_Speed={speed_mm_s} mm/s (throughput={result['throughput_pph']} pph)",
            active_speed_mm_s=speed_mm_s,
            production_count=new_count,
        )
        return result, speed_mm_s, state["fault_s2"]

    if st.button(
        "RUN DIGITAL TWIN FROM PLC",
        type="primary",
        use_container_width=True
    ):

        try:

            with st.spinner(
                "Running PLC-controlled Digital Twin..."
            ):

                result, actual_speed, fault_state = (
                    plc_execute(execute_plc_simulation)
                )

                st.session_state["plc_last_result"] = result
                st.session_state["plc_last_speed"] = actual_speed
                st.session_state["plc_last_fault"] = fault_state

            st.success(
                "PLC-controlled Digital Twin completed!"
            )

        except Exception as error:

            st.error(
                f"Simulation blocked or failed: {error}"
            )

    # ==============================================
    # PLC STATUS
    # ==============================================

    st.divider()

    st.subheader("PLC Status")

    try:

        status = plc_execute(read_plc_status)

        c1, c2, c3 = st.columns(3)

        c1.metric(
            "System",
            "ON" if status["System Start"] else "OFF"
        )

        c2.metric(
            "Conveyor",
            "RUNNING" if status["Conveyor Run"] else "STOPPED"
        )

        c3.metric(
            "Emergency Stop",
            "ACTIVE" if status["Emergency Stop"] else "CLEAR"
        )

        c4, c5, c6 = st.columns(3)

        c4.metric(
            "Active Speed",
            f"{status['Active Speed']} mm/s"
        )

        c5.metric(
            "Production Count",
            status["Production Count"]
        )

        c6.metric(
            "Station 2 Fault",
            "ACTIVE" if status["Station 2 Fault"] else "CLEAR"
        )

        st.write("Additional PLC Signals")

        st.json(status)

    except Exception as error:

        st.error(
            f"Cannot read PLC status: {error}"
        )

    # ==============================================
    # LATEST PLC SIMULATION RESULTS
    # ==============================================

    if "plc_last_result" in st.session_state:

        st.divider()

        st.subheader("Latest PLC Simulation Results")

        result = st.session_state["plc_last_result"]

        c1, c2, c3 = st.columns(3)

        c1.metric(
            "Throughput",
            f"{result['throughput_pph']} parts/hr"
        )

        c2.metric(
            "Energy Consumption",
            f"{result['energy_kwh']} kWh"
        )

        c3.metric(
            "Makespan",
            f"{result['makespan_s']} seconds"
        )

        c4, c5, c6 = st.columns(3)

        c4.metric(
            "Average Waiting",
            f"{result['avg_wait_s']} seconds"
        )

        c5.metric(
            "Machine Utilization",
            f"{result['utilization_pct']}%"
        )

        c6.metric(
            "Maximum Queue",
            result["max_queue"]
        )

        st.write("Complete Simulation Results")

        st.json(result)

    st.caption(
        "ThinkForge PLC Control | Modbus TCP | "
        "Software Mock PLC"
    )


    # ==============================================
    # SQLITE WAL HISTORIAN (LIVE TELEMETRY & EVENTS)
    # ==============================================

    st.divider()
    st.subheader("SQLite WAL Historian — Live Telemetry & Safety Events")

    hist = get_telemetry_history(limit=150)
    if hist:
        hist_df = pd.DataFrame(hist)
        hc1, hc2 = st.columns(2)
        with hc1:
            fig_spd = px.line(
                hist_df,
                x="ts",
                y=["active_speed_mm_s", "proposed_speed_mm_s"],
                title="PLC Active vs. AI Proposed Speed (mm/s)",
            )
            st.plotly_chart(fig_spd, use_container_width=True)
        with hc2:
            fig_cnt = px.line(
                hist_df,
                x="ts",
                y="production_count",
                title="PLC Production Count Over Time",
            )
            st.plotly_chart(fig_cnt, use_container_width=True)
    else:
        st.info("No SQLite telemetry recorded yet. Start bridge/plc_bridge.py to stream 250 ms telemetry.")

    events = get_recent_events(limit=25)
    if events:
        st.dataframe(pd.DataFrame(events), use_container_width=True)

# ==================================================
# OPTIMIZATION
# ==================================================

elif page == "Optimization":

    st.header("AI Optimization Performance")

    st.subheader("Live AI Optimizer (Run & Push to PLC)")
    oc1, oc2, oc3 = st.columns([2, 2, 2])
    opt_method = oc1.selectbox("Solver", ["ga", "ortools"], format_func=lambda m: "DEAP Genetic Algorithm" if m == "ga" else "OR-Tools CP-SAT")
    opt_fault = oc2.checkbox("Simulate 600s Station 2 Breakdown", value=False)
    run_opt_btn = oc3.button("RUN LIVE OPTIMIZER", type="primary", use_container_width=True)

    if run_opt_btn:
        with st.spinner(f"Optimizing 500-part schedule via {opt_method.upper()}..."):
            order = load_order()
            fault_win = (2000.0, 2600.0) if opt_fault else None
            opt_res = run_optimizer(order, method=opt_method, fault_s2_window=fault_win)
            log_optimizer_run(opt_res)
            st.session_state["last_opt_result"] = opt_res

    if "last_opt_result" in st.session_state:
        r = st.session_state["last_opt_result"]
        fifo_m, opt_m = r["fifo"], r["optimized"]
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Cost J (Lower = Better)", f"{r['cost_j']:.4f}", delta=f"{r['cost_j'] - 1.0:.4f}", delta_color="inverse")
        m2.metric("Throughput (pph)", f"{opt_m['throughput_pph']}", delta=f"{opt_m['throughput_pph'] - fifo_m['throughput_pph']:+.2f}")
        m3.metric("Energy / Part (Wh)", f"{opt_m['energy_per_part_wh']}", delta=f"{opt_m['energy_per_part_wh'] - fifo_m['energy_per_part_wh']:+.2f}", delta_color="inverse")
        m4.metric("Recommended PLC Speed", f"{r['best_speed_mm_s']} mm/s")

        if st.button(f"APPLY {r['best_speed_mm_s']} mm/s TO LIVE PLC", use_container_width=True):
            plc = PLCBridge()
            try:
                plc_res = plc.propose_ai_speed(r["best_speed_mm_s"])
                if plc_res["accepted"]:
                    st.success(f"PLC accepted optimized speed: Active_Speed = {plc_res['active_speed_mm_s']} mm/s")
                else:
                    st.error(f"PLC rejected {r['best_speed_mm_s']} mm/s (Active_Speed={plc_res['active_speed_mm_s']})")
            except Exception as err:
                st.error(f"PLC offline or unreachable: {err}")
            finally:
                plc.close()

    st.divider()

    if exp3.empty:

        st.warning("Run the experiments first.")

    else:

        st.subheader("Solver Benchmark Results")

        st.dataframe(
            exp3,
            use_container_width=True
        )

        metric_options = [
            "throughput_pph",
            "avg_wait_s",
            "energy_per_part_wh",
            "cost_j"
        ]

        metric_options = [
            metric for metric in metric_options
            if metric in exp3.columns
        ]

        if metric_options:

            metric = st.selectbox(
                "Select Performance Metric",
                metric_options
            )

            fig = px.bar(
                exp3,
                x="strategy",
                y=metric,
                color="scenario",
                barmode="group",
                title=f"Algorithm Comparison: {metric}"
            )

            st.plotly_chart(
                fig,
                use_container_width=True
            )

        st.subheader("Demand Surge Analysis")

        if not exp4.empty:

            st.dataframe(
                exp4,
                use_container_width=True
            )

            required_columns = [
                "fifo_throughput",
                "ga_throughput"
            ]

            if all(
                column in exp4.columns
                for column in required_columns
            ):

                chart_data = exp4.melt(
                    id_vars=["order_size"],
                    value_vars=required_columns,
                    var_name="Algorithm",
                    value_name="Throughput"
                )

                fig = px.bar(
                    chart_data,
                    x="order_size",
                    y="Throughput",
                    color="Algorithm",
                    barmode="group",
                    title="FIFO vs GA Under Different Demand"
                )

                st.plotly_chart(
                    fig,
                    use_container_width=True
                )


# ==================================================
# EXPERIMENTS
# ==================================================

elif page == "Experiments":

    st.header("Experimental Results")

    st.subheader(
        "Experiment 1: Baseline Characterization"
    )

    if not exp1.empty:

        st.dataframe(
            exp1,
            use_container_width=True
        )

    st.subheader(
        "Experiment 3: Solver Benchmark"
    )

    if not exp3.empty:

        st.dataframe(
            exp3,
            use_container_width=True
        )

    st.subheader(
        "Experiment 4: Demand Surge"
    )

    if not exp4.empty:

        st.dataframe(
            exp4,
            use_container_width=True
        )

    st.subheader("Generated Experimental Plots")

    plots = [
        "plot_ga_convergence.png",
        "plot_solver_benchmark.png",
        "plot_twin_validation.png"
    ]

    for filename in plots:

        path = RESULTS / filename

        if path.exists():

            st.markdown(f"**{filename}**")

            st.image(
                str(path),
                use_container_width=True
            )


# ==================================================
# TWIN VALIDATION
# ==================================================

elif page == "Twin Validation":

    st.header("Digital Twin Accuracy Validation")

    if exp2.empty:

        st.warning(
            "Validation results are not available."
        )

    else:

        c1, c2, c3 = st.columns(3)

        c1.metric(
            "Mean Throughput Error",
            f"{exp2['err_throughput_pct'].mean():.3f}%"
        )

        c2.metric(
            "Mean Energy Error",
            f"{exp2['err_energy_pct'].mean():.3f}%"
        )

        c3.metric(
            "Mean Makespan Error",
            f"{exp2['err_makespan_pct'].mean():.3f}%"
        )

        st.subheader(
            "Validation Across Five Seeds"
        )

        st.dataframe(
            exp2,
            use_container_width=True
        )

        st.subheader(
            "Prediction Error Comparison"
        )

        error_data = pd.DataFrame({
            "Metric": [
                "Throughput",
                "Energy",
                "Makespan"
            ],

            "Error (%)": [
                exp2["err_throughput_pct"].mean(),
                exp2["err_energy_pct"].mean(),
                exp2["err_makespan_pct"].mean()
            ]
        })

        fig = px.bar(
            error_data,
            x="Metric",
            y="Error (%)",
            title="Digital Twin Validation Error"
        )

        st.plotly_chart(
            fig,
            use_container_width=True
        )


# ==================================================
# FOOTER
# ==================================================

st.divider()

st.caption(
    "ThinkForge Digital Twin | "
    "Smart Manufacturing Research and Optimization System"
)
