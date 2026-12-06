import { api } from "./api.js";
import { drawSpeedChart } from "./charts.js";
import {
  renderEvents,
  renderExperimentTables,
  renderFrame,
  renderOptimizerResult,
  renderPlots,
  setButtonBusy,
  setExp4Status,
  showToast,
  valueText,
} from "./components.js";
import { FactoryCanvas } from "./factory_canvas.js";
import { Factory3DViewport } from "./factory_3d.js";
import { LiveWebSocket } from "./websocket.js";

const dom = Object.fromEntries(
  Array.from(document.querySelectorAll("[id]"), (node) => [node.id, node]),
);
const factory = new FactoryCanvas(dom["factory-canvas"]);
let twinMode = "3d";
let selectedStation = "s2";
const STATION_META = {
  s1: { title: "S1 — Preparation Gantry Cell", op: "Pneumatic Clamping & Deburring", cycles: "A:6s · B:8s · C:5s" },
  s2: { title: "S2 — CNC Machining Center (Bottleneck)", op: "Precision Milling + 4.0s ATC Changeover", cycles: "A:14s · B:18s · C:11s" },
  s3: { title: "S3 — Vision Inspection & Pneumatic Sort", op: "Laser Profile Scan & A/B/C Diverter", cycles: "A:5s · B:6s · C:4s" },
};
const factory3d = new Factory3DViewport(dom["factory-3d"], {
  onSelectStation: (stationKey) => {
    selectedStation = stationKey;
    renderStationInspector();
  },
});
const busyActions = new Set();
let latestFrame = null;
let frameReceivedAt = 0;
let websocketState = "connecting";
let optimizerRun = null;
let experimentData = null;
let exp4Run = null;
let toastTimer = null;

function setConnectionState(state) {
  websocketState = state;
  renderLatest();
}

function onFrame(frame, receivedAt) {
  latestFrame = frame;
  frameReceivedAt = receivedAt;
  factory.setSnapshot(frame.cell, receivedAt);
  factory3d.setSnapshot(frame.cell, receivedAt);
  renderLatest();
  renderEvents(frame.events);
  drawSpeedChart(dom["speed-chart"], frame.history);
  if (dom["chart-sample-count"]) {
    dom["chart-sample-count"].textContent = Array.isArray(frame.history)
      ? frame.history.length + " historian samples"
      : "Historian data unavailable";
  }
  updateExp4FromEvents(frame.events);
}

function currentFreshness() {
  if (!latestFrame) return { stale: true, age: null };
  const plc = latestFrame.plc || {};
  const backendAge = plc.state_age_s === null || plc.state_age_s === undefined || plc.state_age_s === ""
    ? null
    : Number(plc.state_age_s);
  const elapsed = Math.max(0, (performance.now() - frameReceivedAt) / 1000);
  const age = backendAge !== null && Number.isFinite(backendAge) ? backendAge + elapsed : null;
  const stale = (plc.plc_connected === true && age === null)
    || age !== null && age > 1.0
    || (performance.now() - frameReceivedAt) > 1200;
  return { stale, age };
}

function renderLatest() {
  if (!latestFrame) {
    if (dom["plc-status"]) dom["plc-status"].textContent = "CONNECTING";
    if (dom["ws-status"]) dom["ws-status"].textContent = "WebSocket " + websocketState;
    return;
  }
  const { stale } = currentFreshness();
  renderFrame(latestFrame, { stale, websocketState });
  const plc = latestFrame.plc || {};
  const cell = latestFrame.cell || {};
  const coils = plc.coils || {};
  const connected = plc.plc_connected === true && cell.plc_connected === true && !stale;
  const moving = connected
    && cell.conveyor_run === true
    && cell.e_stop !== true
    && cell.fault_s2 !== true
    && coils.E_Stop !== true
    && coils.Fault_S2 !== true;
  factory.setMotionAllowed(moving);
  factory3d.setMotionAllowed(moving);
  renderStationInspector();
}

function runAction(key, button, label, operation) {
  if (busyActions.has(key)) return Promise.resolve(null);
  busyActions.add(key);
  setButtonBusy(button, true, label);
  return Promise.resolve()
    .then(operation)
    .finally(() => {
      busyActions.delete(key);
      setButtonBusy(button, false);
    });
}

async function performAction(key, button, label, operation, onSuccess) {
  try {
    const result = await runAction(key, button, label, operation);
    if (result === null) return;
    onSuccess?.(result);
  } catch (error) {
    showToast(error?.message || "The command failed.", "error");
  }
}

function setTwinMode(mode) {
  twinMode = mode === "2d" ? "2d" : "3d";
  const is3d = twinMode === "3d";
  if (dom["factory-canvas"]) dom["factory-canvas"].hidden = is3d;
  if (dom["factory-3d-shell"]) dom["factory-3d-shell"].hidden = !is3d;
  dom["mode-btn-3d"]?.classList.toggle("is-active", is3d);
  dom["mode-btn-2d"]?.classList.toggle("is-active", !is3d);
  factory3d.setActive(is3d);
}

function renderStationInspector() {
  const meta = STATION_META[selectedStation] || STATION_META.s2;
  const cell = latestFrame?.cell || {};
  const plc = latestFrame?.plc || {};
  const st = cell.stations?.[selectedStation] || {};
  const qDepth = cell.queues?.["q" + selectedStation.slice(1)] ?? cell["q" + selectedStation.slice(1)] ?? 0;
  const util = Number(st.utilization_pct || 0);
  const prog = Math.round(Number(st.progress || 0) * 100);
  const faultS2 = Boolean(cell.fault_s2 || plc.coils?.Fault_S2);
  const eStop = Boolean(cell.e_stop || plc.coils?.E_Stop);
  const changeover = selectedStation === "s2" && Boolean(cell.s2_in_changeover);

  if (dom["insp-title"]) dom["insp-title"].textContent = meta.title;
  if (dom["insp-part"]) {
    dom["insp-part"].textContent = st.part_id != null ? `Part #${st.part_id} (Type ${st.part_type})` : "Empty / Idle";
  }
  if (dom["insp-progress"]) {
    dom["insp-progress"].textContent = changeover
      ? `ATC ${Number(cell.changeover_remaining_s || 0).toFixed(1)}s`
      : `${prog}% (${meta.cycles})`;
  }
  if (dom["insp-q-util"]) {
    dom["insp-q-util"].textContent = `Q${qDepth} · ${util.toFixed(1)}%`;
  }

  let opText = meta.op;
  let badgeText = "IDLE";
  let badgeClass = "insp-badge";
  if (eStop) {
    opText = "HARD E-STOP INTERLOCK — LINE FROZEN";
    badgeText = "E-STOP";
    badgeClass = "insp-badge is-fault";
  } else if (selectedStation === "s2" && faultS2) {
    opText = "STATION 2 FAULT INTERLOCK ACTIVE";
    badgeText = "FAULT";
    badgeClass = "insp-badge is-fault";
  } else if (changeover) {
    opText = `Tool Turret Changeover (${Number(cell.changeover_remaining_s || 0).toFixed(1)}s rem)`;
    badgeText = "CHANGEOVER";
    badgeClass = "insp-badge is-warn";
  } else if (st.part_id != null && cell.conveyor_run) {
    opText = `Active: ${meta.op}`;
    badgeText = "RUNNING";
    badgeClass = "insp-badge is-run";
  } else if (!cell.conveyor_run) {
    opText = "Conveyor Halted — Waiting for PLC Start";
    badgeText = "HALTED";
  }

  if (dom["insp-op"]) dom["insp-op"].textContent = opText;
  if (dom["insp-state-badge"]) {
    dom["insp-state-badge"].textContent = badgeText;
    dom["insp-state-badge"].className = badgeClass;
  }

  document.querySelectorAll("[data-inspect-station]").forEach((btn) => {
    btn.classList.toggle("is-active", btn.dataset.inspectStation === selectedStation);
  });
  document.querySelectorAll(".station-card[data-station]").forEach((card) => {
    card.classList.toggle("is-selected", card.dataset.station === selectedStation);
  });

  const bins = factory3d.getSortedCounts();
  if (dom["bin-count-a"]) dom["bin-count-a"].textContent = String(bins.A);
  if (dom["bin-count-b"]) dom["bin-count-b"].textContent = String(bins.B);
  if (dom["bin-count-c"]) dom["bin-count-c"].textContent = String(bins.C);
}

function init3DWorkspace() {
  document.querySelectorAll("[data-twin-mode]").forEach((btn) => {
    btn.addEventListener("click", () => setTwinMode(btn.dataset.twinMode));
  });

  document.querySelectorAll("[data-cam-preset]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-cam-preset]").forEach((b) => b.classList.remove("is-active"));
      btn.classList.add("is-active");
      factory3d.setCameraPreset(btn.dataset.camPreset);
    });
  });

  dom["toggle-tf-frames"]?.addEventListener("click", () => {
    const next = !dom["toggle-tf-frames"].classList.contains("is-active");
    dom["toggle-tf-frames"].classList.toggle("is-active", next);
    dom["toggle-tf-frames"].setAttribute("aria-pressed", String(next));
    factory3d.setShowTfFrames(next);
  });

  dom["toggle-3d-labels"]?.addEventListener("click", () => {
    const next = !dom["toggle-3d-labels"].classList.contains("is-active");
    dom["toggle-3d-labels"].classList.toggle("is-active", next);
    dom["toggle-3d-labels"].setAttribute("aria-pressed", String(next));
    factory3d.setShowLabels(next);
  });

  const selectAndInspect = (stationKey, focusCam = false) => {
    selectedStation = stationKey;
    factory3d.selectStation(stationKey, false);
    if (focusCam && twinMode === "3d") {
      factory3d.setCameraPreset(stationKey);
    }
    renderStationInspector();
  };

  document.querySelectorAll("[data-inspect-station]").forEach((btn) => {
    btn.addEventListener("click", () => selectAndInspect(btn.dataset.inspectStation, false));
  });
  document.querySelectorAll(".station-card[data-station]").forEach((card) => {
    card.addEventListener("click", () => selectAndInspect(card.dataset.station, true));
  });

  dom["hud-focus-cam"]?.addEventListener("click", () => factory3d.setCameraPreset(selectedStation));

  dom["hud-fault-toggle"]?.addEventListener("click", async () => {
    const curr = Boolean(latestFrame?.cell?.fault_s2 || latestFrame?.plc?.coils?.Fault_S2);
    try {
      const resp = await fetch("/api/plc/fault-s2", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ active: !curr }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Fault toggle failed");
      showToast(!curr ? "Station 2 Fault interlock injected." : "Station 2 Fault cleared.", !curr ? "warning" : "info");
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  dom["hud-unsafe-test"]?.addEventListener("click", async () => {
    try {
      const resp = await fetch("/api/plc/speed", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ speed_mm_s: 900 }),
      });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.error || "Speed proposal failed");
      const active = data.active_speed_mm_s ?? data.plc?.registers?.Active_Speed ?? "safe";
      showToast(`PLC rejected 900 mm/s — Active_Speed preserved at ${active} mm/s.`, "warning");
    } catch (err) {
      showToast(err.message, "error");
    }
  });

  setTwinMode("3d");
  renderStationInspector();
}

function attachControlEvents() {
  init3DWorkspace();
  dom["plc-start"]?.addEventListener("click", () => {
    performAction("plc-start", dom["plc-start"], "STARTING…", () => api.start(), () => {
      showToast("PLC start command accepted by the gateway; waiting for the PLC state.");
    });
  });
  dom["plc-stop"]?.addEventListener("click", () => {
    performAction("plc-stop", dom["plc-stop"], "STOPPING…", () => api.stop(), () => {
      showToast("PLC stop command accepted; line state will follow live PLC telemetry.", "warning");
    });
  });

  const activateEstop = (button) => performAction("plc-estop", button, "ACTIVATING…", () => api.estop(true), () => {
    showToast("E-stop command sent. Production will not restart when the stop is reset.", "warning");
  });
  dom["top-estop"]?.addEventListener("click", (event) => activateEstop(event.currentTarget));
  dom["panel-estop"]?.addEventListener("click", (event) => activateEstop(event.currentTarget));

  dom["reset-estop"]?.addEventListener("click", () => {
    if (!window.confirm("Reset the E-stop input? This does not restart production; Start remains a separate operator action.")) return;
    performAction("reset-estop", dom["reset-estop"], "RESETTING…", () => api.estop(false), () => {
      showToast("E-stop reset command sent. Production remains stopped until a deliberate Start.", "warning");
    });
  });

  dom["fault-s2"]?.addEventListener("click", (event) => {
    const active = latestFrame?.plc?.coils?.Fault_S2 === true;
    const next = !active;
    if (next && !window.confirm("Activate the S2 fault input? The PLC interlock will determine the resulting line state.")) return;
    performAction("fault-s2", event.currentTarget, next ? "ACTIVATING…" : "CLEARING…", () => api.faultS2(next), () => {
      showToast(next ? "S2 fault command sent; awaiting PLC telemetry." : "S2 fault clear command sent. A deliberate restart may be required.", "warning");
    });
  });

  dom["speed-form"]?.addEventListener("submit", (event) => {
    event.preventDefault();
    const field = dom["speed-input"];
    if (!field?.reportValidity()) return;
    const speed = Number(field.value);
    if (!Number.isInteger(speed) || speed < 50 || speed > 1200) {
      showToast("Enter an integer proposal from 50 through 1200 mm/s.", "error");
      return;
    }
    sendSpeed(speed, dom["send-speed"]);
  });
  dom["unsafe-speed"]?.addEventListener("click", (event) => sendSpeed(900, event.currentTarget));

  dom["reset-batch"]?.addEventListener("click", (event) => {
    if (!window.confirm("Reset the live production batch? This resets twin positions and counters; it does not change PLC state.")) return;
    performAction("cell-control", event.currentTarget, "RESETTING…", () => api.controlCell({ reset_batch: true }), (response) => {
      showToast("Live batch reset from backend response: " + valueText(response.cell?.total_parts) + " parts in the selected order.");
    });
  });

  document.querySelectorAll("[data-time-scale]").forEach((button) => {
    button.addEventListener("click", (event) => {
      const scale = Number(event.currentTarget.dataset.timeScale);
      performAction("cell-control", event.currentTarget, "SETTING…", () => api.controlCell({ time_scale: scale }), (response) => {
        showToast("Cell time scale set to " + valueText(response.cell?.time_scale) + "× by the backend.");
      });
    });
  });
  dom["noise-toggle"]?.addEventListener("change", (event) => {
    const checkbox = event.currentTarget;
    performAction("cell-control", checkbox, "SAVING…", () => api.controlCell({ noise: checkbox.checked }), (response) => {
      checkbox.checked = response.cell?.noise === true;
      showToast("Cell noise setting updated from the backend response.");
    });
  });

  dom["run-optimizer"]?.addEventListener("click", () => runOptimizer(false));
  dom["apply-optimizer"]?.addEventListener("click", () => {
    if (!optimizerRun) return;
    const ok = window.confirm(
      "The selected optimizer will run again with apply_to_plc=true. The PLC remains the authority for speed acceptance. Continue?",
    );
    if (ok) runOptimizer(true);
  });

  dom["run-exp4"]?.addEventListener("click", (event) => {
    const existingId = maxEventId(latestFrame?.events);
    performAction("exp4", event.currentTarget, "STARTING PROOF…", () => api.runExp4(), (response) => {
      const run = response.experiment || {};
      exp4Run = { runId: run.run_id || null, startId: existingId, status: run.status || "running" };
      const suffix = run.run_id ? " · " + run.run_id.slice(0, 8) : "";
      setExp4Status("RUNNING · awaiting SQLite proof events" + suffix, "running");
      showToast("Experiment 4 proof sequence accepted by the backend.");
    });
  });

  document.querySelectorAll("[data-view-target]").forEach((button) => {
    button.addEventListener("click", () => showView(button.dataset.viewTarget));
  });
  document.querySelectorAll("[data-reload-experiments]").forEach((button) => {
    button.addEventListener("click", (event) => loadExperiments(event.currentTarget));
  });
  window.addEventListener("resize", () => {
    if (latestFrame) drawSpeedChart(dom["speed-chart"], latestFrame.history);
  });
}

function sendSpeed(speed, button) {
  performAction("speed-proposal", button, "SENDING…", () => api.proposeSpeed(speed), (response) => {
    const proposed = response.proposed_speed_mm_s ?? speed;
    const active = valueText(response.active_speed_mm_s);
    if (response.rejected === true || response.accepted === false) {
      showToast("PLC rejected " + proposed + " mm/s; active speed remains " + active + " mm/s.", "warning");
    } else if (response.accepted === true) {
      showToast("PLC accepted " + proposed + " mm/s; active register reports " + active + " mm/s.");
    } else {
      showToast("Speed proposal sent. Acceptance will be read from the PLC response or live telemetry.", "warning");
    }
  });
}

async function runOptimizer(applyToPlc) {
  const method = dom["optimizer-method"]?.value || "ga";
  const fault = dom["optimizer-fault"]?.checked === true;
  const button = applyToPlc ? dom["apply-optimizer"] : dom["run-optimizer"];
  await performAction(
    "optimizer",
    button,
    applyToPlc ? "RUNNING & APPLYING…" : "OPTIMIZING…",
    () => api.runOptimizer(method, fault, applyToPlc),
    (response) => {
      const result = response.result;
      optimizerRun = { method, fault, result };
      renderOptimizerResult(dom["optimizer-result"], result, applyToPlc ? response.applied_to_plc : null);
      renderOptimizerResult(dom["optimizer-archive-result"], result, applyToPlc ? response.applied_to_plc : null);
      if (dom["apply-optimizer"]) dom["apply-optimizer"].disabled = false;
      if (applyToPlc) {
        const applied = response.applied_to_plc;
        if (applied?.accepted === true) showToast("Optimizer re-run completed and PLC accepted the proposed speed. Schedule reset followed PLC acceptance.");
        else if (applied?.rejected === true) showToast("Optimizer re-run completed; PLC rejected the proposed speed and retained active speed.", "warning");
        else showToast("Optimizer ran, but the apply response did not report PLC acceptance.", "warning");
      } else {
        showToast("Optimizer completed: " + String(result?.strategy || "strategy reported") + ". KPI values are the returned result.");
      }
    },
  );
}

function showView(viewId) {
  document.querySelectorAll("[data-view]").forEach((view) => {
    const active = view.id === viewId;
    view.hidden = !active;
    view.classList.toggle("is-active", active);
  });
  document.querySelectorAll("[data-view-target]").forEach((button) => {
    const active = button.dataset.viewTarget === viewId;
    button.classList.toggle("is-active", active);
    button.setAttribute("aria-selected", String(active));
  });
  if (viewId !== "live-view" && !experimentData) loadExperiments();
  if (latestFrame) requestAnimationFrame(() => drawSpeedChart(dom["speed-chart"], latestFrame.history));
}

async function loadExperiments(button = null) {
  try {
    if (button) setButtonBusy(button, true, "LOADING…");
    const response = await api.experiments();
    experimentData = response.experiments || {};
    renderPlots(dom["benchmark-plots"], [
      ["Solver benchmark", "plot_solver_benchmark.png"],
      ["GA convergence", "plot_ga_convergence.png"],
      ["Experiment 4 safety recovery", "plot_exp4_safety_recovery.png"],
    ]);
    renderPlots(dom["validation-plots"], [["Twin validation", "plot_twin_validation.png"]]);
    renderExperimentTables(dom["benchmark-tables"], experimentData, ["exp1", "exp2", "exp3", "exp4", "exp5"]);
    renderExperimentTables(dom["validation-tables"], experimentData, ["exp2"]);
    if (button) showToast("Experiment tables loaded from /api/experiments.");
  } catch (error) {
    for (const id of ["benchmark-tables", "validation-tables"]) {
      const target = dom[id];
      if (target) {
        target.replaceChildren();
        const text = document.createElement("p");
        text.className = "empty-state panel";
        text.textContent = error?.message || "Experiment results could not be loaded.";
        target.append(text);
      }
    }
    if (button) showToast(error?.message || "Experiment results could not be loaded.", "error");
  } finally {
    if (button) setButtonBusy(button, false);
  }
}

function updateExp4FromEvents(events) {
  if (!exp4Run || exp4Run.status !== "running" || !Array.isArray(events)) return;
  const newer = events.filter((item) => Number(item?.id) > Number(exp4Run.startId));
  const failed = newer.find((item) => item?.event_type === "EXP4_FAILED");
  if (failed) {
    exp4Run.status = "failed";
    setExp4Status("FAILED · " + String(failed.details || "failure event recorded"), "failed");
    return;
  }
  const steps = newer.filter((item) => item?.event_type === "EXP4_STEP_PASSED");
  const latest = steps[0];
  if (steps.length >= 6) {
    exp4Run.status = "passed";
    setExp4Status("6 / 6 STEPS PASSED · last event " + (latest?.ts ? new Date(latest.ts).toLocaleTimeString() : ""), "passed");
  } else if (steps.length > 0) {
    setExp4Status(steps.length + " / 6 STEPS PASSED · " + String(latest?.details || ""), "running");
  }
}

function maxEventId(events) {
  if (!Array.isArray(events)) return 0;
  return events.reduce((maximum, item) => Math.max(maximum, Number(item?.id) || 0), 0);
}

function tickFreshness() {
  if (!latestFrame) return;
  renderLatest();
}

attachControlEvents();
const liveSocket = new LiveWebSocket({ onFrame, onStatus: setConnectionState });
liveSocket.connect();
window.setInterval(tickFreshness, 250);
