const STATIONS = ["s1", "s2", "s3"];
const ELEMENTS = new Map();
const KPI_FIELDS = [
  ["throughput_pph", "Throughput", "parts/hr"],
  ["energy_per_part_wh", "Energy / part", "Wh"],
  ["avg_wait_s", "Average wait", "s"],
  ["max_queue", "Maximum queue", "parts"],
  ["makespan_s", "Makespan", "s"],
  ["downtime_s", "Downtime", "s"],
];

export function renderFrame(frame, { stale, websocketState }) {
  const plc = frame?.plc;
  const cell = frame?.cell;
  if (!plc || !cell) return;
  const coils = plc.coils || {};
  const registers = plc.holding_registers || {};
  const online = plc.plc_connected === true && !stale;
  const estop = coils.E_Stop === true || cell.e_stop === true;
  const fault = coils.Fault_S2 === true || cell.fault_s2 === true;
  const rejected = coils.AI_Speed_Rejected === true;
  const activeSpeed = valueText(registers.Active_Speed, 0);
  const proposedSpeed = valueText(registers.AI_Proposed_Speed, 0);
  const productionCount = valueText(registers.Production_Count, 0);

  setText("active-speed-top", activeSpeed);
  setText("active-speed", activeSpeed);
  setText("gauge-number", activeSpeed === "—" ? "—" : activeSpeed);
  setText("production-count-top", productionCount);
  setText("power-top", valueText(cell.live_power_kw, 2));
  setText("cell-snapshot-time", timeText(plc.last_good_ts));

  const plcText = plc.plc_connected !== true ? "OFFLINE" : stale ? "STALE" : "ONLINE";
  setText("plc-status", plcText);
  setIndicator("plc-dot", plc.plc_connected !== true ? "bad" : stale ? "warn" : "good");
  const conveyorValue = plc.plc_connected === true
    ? (coils.Conveyor_Run === true ? "RUNNING" : coils.Conveyor_Run === false ? "HALTED" : "UNKNOWN")
    : "UNKNOWN";
  setText("conveyor-status", conveyorValue);
  setIndicator("conveyor-dot", conveyorValue === "RUNNING" && online ? "good" : conveyorValue === "HALTED" ? "warn" : "muted");

  const wsLabels = {
    connected: "WebSocket live",
    connecting: "WebSocket connecting",
    reconnecting: "WebSocket reconnecting",
    error: "WebSocket error · retrying",
    "invalid-frame": "WebSocket frame unavailable",
  };
  setText("ws-status", wsLabels[websocketState] || "WebSocket " + String(websocketState || "unknown"));
  setIndicator("ws-dot", websocketState === "connected" ? "good" : websocketState === "reconnecting" || websocketState === "error" ? "warn" : "muted");

  const cellStopped = cell.conveyor_run !== true || estop || fault || !online;
  const cellLabel = !online ? "STALE / DISCONNECTED" : estop ? "E-STOP ACTIVE" : fault ? "S2 FAULT" : cell.conveyor_run ? "CELL RUNNING" : "CELL HALTED";
  setText("cell-state-label", cellLabel);
  setIndicator("cell-dot", !online ? "bad" : estop || fault ? "bad" : cell.conveyor_run ? "good" : "warn");
  const cellState = element("cell-state-label")?.parentElement;
  cellState?.classList.toggle("is-running", online && cell.conveyor_run === true && !estop && !fault);
  cellState?.classList.toggle("is-halted", online && cellStopped && !estop && !fault);

  const estopButton = element("top-estop");
  estopButton?.classList.toggle("is-active", estop);
  estopButton?.setAttribute("aria-label", estop ? "Emergency stop is active" : "Activate emergency stop");
  setText("top-estop-label", estop ? "E-STOP ACTIVE" : "E-STOP");
  if (estopButton) estopButton.disabled = estop;
  const panelEstop = element("panel-estop");
  if (panelEstop) {
    panelEstop.disabled = estop;
    panelEstop.textContent = estop ? "E-STOP ACTIVE" : "E-STOP";
  }
  setText("fault-s2", fault ? "CLEAR S2 FAULT" : "ACTIVATE S2 FAULT");
  setText("safety-chip", estop ? "E-STOP LATCHED" : fault ? "S2 INTERLOCK" : !online ? "PLC UNAVAILABLE" : "PLC STATE LIVE");
  element("safety-chip")?.classList.toggle("is-bad", estop || fault || plc.plc_connected !== true);
  element("safety-chip")?.classList.toggle("is-warn", stale && plc.plc_connected === true);
  element("safety-chip")?.classList.toggle("is-good", online && !estop && !fault);

  const gauge = element("gauge-value");
  const speedNumber = asNumber(registers.Active_Speed);
  if (gauge) {
    const circumference = 2 * Math.PI * 47;
    const fraction = speedNumber === null ? 0 : Math.max(0, Math.min(1, speedNumber / 1200));
    gauge.setAttribute("stroke-dasharray", (circumference * fraction) + " " + circumference);
    gauge.classList.toggle("is-unsafe", speedNumber !== null && speedNumber > 600);
  }
  const safeArc = element("gauge-value")?.previousElementSibling;
  if (safeArc) {
    const circumference = 2 * Math.PI * 47;
    safeArc.setAttribute("stroke-dasharray", (circumference * (500 / 1200)) + " " + circumference);
    safeArc.setAttribute("stroke-dashoffset", String(-circumference * (100 / 1200)));
  }

  renderInterlocks({ plc, stale, estop, fault, rejected });
  renderStations(cell, fault);
  renderCellControls(cell);
  const input = element("speed-input");
  if (input && document.activeElement !== input && proposedSpeed !== "—") input.value = proposedSpeed;
}

export function renderInterlocks({ plc, stale, estop, fault, rejected }) {
  const target = element("interlock-banners");
  if (!target) return;
  target.replaceChildren();
  const banners = [];
  if (plc.plc_connected !== true) banners.push(["danger", "PLC DISCONNECTED — values are last observed; cell motion is frozen."]);
  else if (stale) banners.push(["warning", "TELEMETRY STALE — cell motion is frozen until fresh PLC data arrives."]);
  if (estop) banners.push(["danger", "E-STOP ACTIVE — Start remains low until the operator deliberately restarts."]);
  if (fault) banners.push(["warning", "S2 FAULT ACTIVE — conveyor state is controlled by the PLC interlock."]);
  if (rejected) banners.push(["danger", "PLC REJECTED THE LAST SPEED PROPOSAL — active speed remains PLC-owned."]);
  for (const [kind, message] of banners) {
    const banner = document.createElement("div");
    banner.className = "banner is-" + kind;
    banner.textContent = message;
    target.append(banner);
  }
}

export function renderStations(cell, faultS2) {
  const queues = cell.queues || {};
  for (const key of STATIONS) {
    const station = cell.stations?.[key];
    const number = station ? asNumber(station.utilization_pct) : null;
    const util = element(key + "-util");
    const meter = element(key + "-util-meter");
    const progress = station ? asNumber(station.progress) : null;
    const progressMeter = element(key + "-progress");
    setText("q" + key.slice(1) + "-depth", valueText(queues["q" + key.slice(1)], 0));
    if (util) util.textContent = number === null ? "—" : number.toFixed(0) + "%";
    if (meter?.parentElement) {
      meter.parentElement.hidden = number === null;
      if (number !== null) meter.style.width = clamp(number, 0, 100) + "%";
    }
    if (progressMeter?.parentElement) {
      progressMeter.parentElement.hidden = progress === null;
      if (progress !== null) progressMeter.style.width = (clamp(progress, 0, 1) * 100) + "%";
    }
    const occupant = element(key + "-occupancy");
    if (occupant) {
      if (!station) occupant.textContent = "Station telemetry unavailable";
      else if (station.part_id === null || station.part_id === undefined) occupant.textContent = "No part at station";
      else {
        const type = station.part_type ? " · Type " + station.part_type : "";
        const pct = progress === null ? "" : " · " + Math.round(clamp(progress, 0, 1) * 100) + "%";
        occupant.textContent = "Part " + station.part_id + type + pct;
      }
      occupant.classList.toggle("has-part", Boolean(station && station.part_id !== null && station.part_id !== undefined));
    }
    const card = document.querySelector('[data-station="' + key + '"]');
    card?.classList.toggle("is-fault", key === "s2" && faultS2);
    const remaining = key === "s2" ? asNumber(station?.changeover_remaining_s) : null;
    card?.classList.toggle("is-changeover", remaining !== null && remaining > 0);
    if (key === "s2") {
      const note = element("changeover-note");
      if (note) {
        note.hidden = remaining === null || remaining <= 0;
        note.textContent = remaining !== null && remaining > 0
          ? "TOOLING CHANGEOVER · " + remaining.toFixed(1) + " s remaining"
          : "";
      }
    }
  }
}

export function renderCellControls(cell) {
  document.querySelectorAll("[data-time-scale]").forEach((button) => {
    button.classList.toggle("is-active", Number(button.dataset.timeScale) === Number(cell.time_scale));
  });
  const noise = element("noise-toggle");
  if (noise && typeof cell.noise === "boolean") noise.checked = cell.noise;
}

export function renderEvents(events) {
  const target = element("event-rows");
  if (!target) return;
  if (!Array.isArray(events)) {
    target.replaceChildren();
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 4;
    cell.className = "empty-row";
    cell.textContent = "Event telemetry unavailable in this frame.";
    row.append(cell);
    target.append(row);
    return;
  }
  const signature = events.map((row) => row?.id ?? row?.ts ?? "").join("|");
  if (target.dataset.signature === signature) return;
  target.dataset.signature = signature;
  target.replaceChildren();
  if (!events.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 4;
    cell.className = "empty-row";
    cell.textContent = "No SQLite events have been recorded.";
    row.append(cell);
    target.append(row);
    return;
  }
  for (const item of events) {
    const row = document.createElement("tr");
    appendCell(row, timeText(item?.ts), "mono");
    appendCell(row, item?.event_type ?? "—", "mono");
    appendCell(row, item?.details ?? "—");
    const severity = document.createElement("td");
    const label = document.createElement("span");
    const normalized = String(item?.severity ?? "INFO").toLowerCase();
    label.className = "severity is-" + (["info", "warning", "error", "critical"].includes(normalized) ? normalized : "info");
    label.textContent = String(item?.severity ?? "UNKNOWN");
    severity.append(label);
    row.append(severity);
    target.append(row);
  }
}

export function renderOptimizerResult(target, result, appliedToPlc = null) {
  if (!target) return;
  target.replaceChildren();
  if (!result || typeof result !== "object") {
    target.append(emptyParagraph("No optimizer result in this session."));
    return;
  }
  const summary = document.createElement("div");
  summary.className = "optimizer-summary";
  summary.append(summaryText("STRATEGY ", result.strategy));
  summary.append(summaryText("BEST SPEED ", valueText(result.best_speed_mm_s, 0) + " mm/s"));
  summary.append(summaryText("COST J ", valueText(result.cost_j, 4)));
  if (Array.isArray(result.sequence)) summary.append(summaryText("SEQUENCE ", result.sequence.length + " parts"));
  target.append(summary);

  if (appliedToPlc && typeof appliedToPlc === "object") {
    const line = document.createElement("p");
    line.className = "empty-state";
    line.textContent = appliedToPlc.accepted === true
      ? "PLC accepted the applied speed proposal. Active speed will update from the live PLC register."
      : appliedToPlc.rejected === true
        ? "PLC rejected the applied speed proposal; its active speed was retained."
        : "Apply response received; acceptance was not reported.";
    target.append(line);
  }

  const fifo = result.fifo && typeof result.fifo === "object" ? result.fifo : {};
  const optimized = result.optimized && typeof result.optimized === "object" ? result.optimized : {};
  const table = document.createElement("table");
  table.className = "kpi-table";
  const head = document.createElement("thead");
  const heading = document.createElement("tr");
  for (const label of ["KPI", "FIFO baseline", "Optimizer"]) {
    const th = document.createElement("th");
    th.textContent = label;
    heading.append(th);
  }
  head.append(heading);
  const body = document.createElement("tbody");
  let anyMetric = false;
  for (const [key, label, unit] of KPI_FIELDS) {
    const fifoValue = asNumber(fifo[key]);
    const optimizedValue = asNumber(optimized[key]);
    if (fifoValue === null && optimizedValue === null) continue;
    anyMetric = true;
    const row = document.createElement("tr");
    appendCell(row, label + " · " + unit);
    appendCell(row, fifoValue === null ? "—" : formatMetric(fifoValue));
    appendCell(row, optimizedValue === null ? "—" : formatMetric(optimizedValue));
    body.append(row);
  }
  if (anyMetric) {
    table.append(head, body);
    target.append(table);
  } else {
    target.append(emptyParagraph("This optimizer response contains no comparable KPI fields."));
  }
}

export function renderExperimentTables(target, experiments, selectedKeys) {
  if (!target) return;
  target.replaceChildren();
  if (!experiments || typeof experiments !== "object") {
    target.append(emptyParagraph("Experiment data is unavailable."));
    return;
  }
  let count = 0;
  for (const key of selectedKeys) {
    const group = experiments[key];
    if (!group || typeof group !== "object") continue;
    for (const [filename, tableData] of Object.entries(group)) {
      if (!tableData || !Array.isArray(tableData.columns) || !Array.isArray(tableData.rows)) continue;
      count += 1;
      const card = document.createElement("section");
      card.className = "experiment-card";
      const title = document.createElement("h2");
      title.textContent = key.toUpperCase() + " · " + filename;
      card.append(title);
      if (!tableData.columns.length || !tableData.rows.length) {
        card.append(emptyParagraph("The existing experiment table has no rows."));
        target.append(card);
        continue;
      }
      const wrap = document.createElement("div");
      wrap.className = "data-table-wrap";
      const table = document.createElement("table");
      table.className = "data-table";
      const thead = document.createElement("thead");
      const header = document.createElement("tr");
      for (const column of tableData.columns) {
        const th = document.createElement("th");
        th.textContent = String(column);
        header.append(th);
      }
      thead.append(header);
      const tbody = document.createElement("tbody");
      const limit = 50;
      for (const rowData of tableData.rows.slice(0, limit)) {
        const row = document.createElement("tr");
        for (const column of tableData.columns) {
          const td = document.createElement("td");
          td.textContent = rowData?.[column] ?? "—";
          row.append(td);
        }
        tbody.append(row);
      }
      table.append(thead, tbody);
      wrap.append(table);
      card.append(wrap);
      if (tableData.rows.length > limit) {
        const note = document.createElement("p");
        note.className = "table-note";
        note.textContent = "Showing first " + limit + " of " + tableData.rows.length + " rows from the existing results file.";
        card.append(note);
      }
      target.append(card);
    }
  }
  if (!count) {
    const message = selectedKeys.map((key) => key.toUpperCase()).join(", ");
    target.append(emptyParagraph("No result tables for " + message + " were returned by /api/experiments."));
  }
}

export function renderPlots(target, files) {
  if (!target) return;
  target.replaceChildren();
  for (const [title, filename] of files) {
    const card = document.createElement("section");
    card.className = "plot-card";
    const heading = document.createElement("h2");
    heading.textContent = title;
    const image = document.createElement("img");
    image.src = "/results/" + filename;
    image.alt = title + " plot served by the SCADA results route";
    image.loading = "lazy";
    image.addEventListener("error", () => {
      const unavailable = document.createElement("p");
      unavailable.className = "empty-state";
      unavailable.textContent = "This plot is not available from the current results directory.";
      card.replaceChildren(heading, unavailable);
    }, { once: true });
    card.append(heading, image);
    target.append(card);
  }
}

export function setExp4Status(text, state = "neutral") {
  const target = element("exp4-status");
  if (!target) return;
  target.textContent = text;
  target.dataset.state = state;
}

export function setButtonBusy(button, busy, label, idleLabel) {
  if (!button) return;
  button.disabled = busy;
  if (busy) {
    button.dataset.idleLabel = idleLabel || button.textContent;
    button.textContent = label || "WORKING…";
  } else if (button.dataset.idleLabel) {
    button.textContent = button.dataset.idleLabel;
    delete button.dataset.idleLabel;
  } else if (idleLabel) {
    button.textContent = idleLabel;
  }
}

export function showToast(message, kind = "success") {
  const toast = element("toast");
  if (!toast) return;
  toast.textContent = message;
  toast.className = "toast" + (kind === "error" ? " is-error" : kind === "warning" ? " is-warning" : "");
  toast.hidden = false;
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => { toast.hidden = true; }, 5200);
}

export function timeText(value) {
  if (typeof value !== "string" || !value) return "—";
  const parsed = new Date(value);
  if (!Number.isFinite(parsed.getTime())) return value;
  return new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false }).format(parsed);
}

export function valueText(value, decimals = 0) {
  const number = asNumber(value);
  return number === null ? "—" : number.toLocaleString(undefined, { maximumFractionDigits: decimals, minimumFractionDigits: decimals });
}

function formatMetric(number) {
  return number.toLocaleString(undefined, { maximumFractionDigits: 2 });
}

function appendCell(row, text, className = "") {
  const cell = document.createElement("td");
  cell.textContent = String(text ?? "—");
  if (className) cell.className = className;
  row.append(cell);
}

function summaryText(label, value) {
  const item = document.createElement("span");
  item.append(document.createTextNode(label));
  const strong = document.createElement("b");
  strong.textContent = String(value ?? "—");
  item.append(strong);
  return item;
}

function emptyParagraph(text) {
  const paragraph = document.createElement("p");
  paragraph.className = "empty-state";
  paragraph.textContent = text;
  return paragraph;
}

function setText(id, value) {
  const node = element(id);
  if (node) node.textContent = String(value ?? "—");
}

function setIndicator(id, state) {
  const node = element(id);
  if (!node) return;
  node.classList.remove("is-good", "is-bad", "is-warn", "is-muted");
  node.classList.add(state === "good" ? "is-good" : state === "bad" ? "is-bad" : state === "warn" ? "is-warn" : "is-muted");
}

function element(id) {
  if (!ELEMENTS.has(id)) ELEMENTS.set(id, document.getElementById(id));
  return ELEMENTS.get(id);
}

function asNumber(value) {
  if (value === null || value === undefined || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}
