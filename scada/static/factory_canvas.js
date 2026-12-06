const PART_COLORS = {
  A: "#34d399",
  B: "#f59e0b",
  C: "#22c55e",
};

const STATION_KEYS = ["s1", "s2", "s3"];

export class FactoryCanvas {
  constructor(canvas) {
    this.canvas = canvas;
    this.context = canvas.getContext("2d");
    this.previous = null;
    this.current = null;
    this.motionAllowed = false;
    this.animationId = 0;
    this.pixelRatio = Math.min(2, window.devicePixelRatio || 1);
    this.resizeObserver = new ResizeObserver(() => this.resize());
    this.resizeObserver.observe(canvas);
    this.resize();
    this.animationId = requestAnimationFrame((time) => this.draw(time));
  }

  setSnapshot(cell, receivedAt) {
    if (this.current && receivedAt > this.current.receivedAt) {
      this.previous = this.current;
    }
    this.current = { cell, receivedAt };
  }

  setMotionAllowed(value) {
    this.motionAllowed = Boolean(value);
  }

  resize() {
    const rect = this.canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    this.pixelRatio = Math.min(2, window.devicePixelRatio || 1);
    this.canvas.width = Math.round(rect.width * this.pixelRatio);
    this.canvas.height = Math.round(rect.height * this.pixelRatio);
    this.context.setTransform(this.pixelRatio, 0, 0, this.pixelRatio, 0, 0);
  }

  draw(now) {
    const rect = this.canvas.getBoundingClientRect();
    const ctx = this.context;
    const width = rect.width;
    const height = rect.height;
    if (width > 0 && height > 0) {
      ctx.setTransform(this.pixelRatio, 0, 0, this.pixelRatio, 0, 0);
      ctx.clearRect(0, 0, width, height);
      ctx.fillStyle = "#101720";
      ctx.fillRect(0, 0, width, height);
      this.drawGrid(ctx, width, height);
      if (!this.current) {
        this.drawUnavailable(ctx, width, height);
      } else {
        const cell = this.interpolatedCell(now);
        this.drawLine(ctx, width, height, cell);
      }
    }
    this.animationId = requestAnimationFrame((time) => this.draw(time));
  }

  drawGrid(ctx, width, height) {
    ctx.strokeStyle = "#1b2632";
    ctx.lineWidth = 1;
    for (let x = 28; x < width; x += 42) {
      ctx.beginPath();
      ctx.moveTo(x + 0.5, 0);
      ctx.lineTo(x + 0.5, height);
      ctx.stroke();
    }
    for (let y = 30; y < height; y += 34) {
      ctx.beginPath();
      ctx.moveTo(0, y + 0.5);
      ctx.lineTo(width, y + 0.5);
      ctx.stroke();
    }
  }

  drawUnavailable(ctx, width, height) {
    ctx.fillStyle = "#8b949e";
    ctx.textAlign = "center";
    ctx.font = "600 11px Cascadia Code, Consolas, monospace";
    ctx.fillText("WAITING FOR A LIVE CELL SNAPSHOT", width / 2, height / 2);
    ctx.fillStyle = "#647183";
    ctx.font = "10px Segoe UI, sans-serif";
    ctx.fillText("No product positions or station values are available yet.", width / 2, height / 2 + 22);
  }

  interpolatedCell(now) {
    const current = this.current;
    if (!this.motionAllowed || !this.previous || !current) return current.cell;
    const interval = current.receivedAt - this.previous.receivedAt;
    if (interval <= 0 || interval > 350) return current.cell;

    // Render one sample interval behind the live frame. This interpolates only
    // between two backend snapshots; the browser never advances the cell.
    const playhead = now - interval;
    const fraction = Math.max(0, Math.min(1, (playhead - this.previous.receivedAt) / interval));
    const priorParts = new Map((this.previous.cell.parts || []).map((part) => [part.part_id, part]));
    const parts = (current.cell.parts || []).map((part) => {
      const before = priorParts.get(part.part_id);
      if (!before || !Number.isFinite(Number(before.x_m)) || !Number.isFinite(Number(part.x_m))) return part;
      return { ...part, x_m: Number(before.x_m) + (Number(part.x_m) - Number(before.x_m)) * fraction };
    });
    const elapsedBefore = Number(this.previous.cell.sim_elapsed_s);
    const elapsedCurrent = Number(current.cell.sim_elapsed_s);
    const simElapsed = Number.isFinite(elapsedBefore) && Number.isFinite(elapsedCurrent)
      ? elapsedBefore + (elapsedCurrent - elapsedBefore) * fraction
      : current.cell.sim_elapsed_s;
    return { ...current.cell, parts, sim_elapsed_s: simElapsed };
  }

  drawLine(ctx, width, height, cell) {
    const left = Math.max(66, width * 0.07);
    const right = width - Math.max(66, width * 0.07);
    const lineY = height * 0.57;
    const mapX = (metres) => left + ((Number(metres) + 2) / 8) * (right - left);
    const positions = { infeed: mapX(-2), s1: mapX(0), s2: mapX(2), s3: mapX(4), outfeed: mapX(6) };

    ctx.textAlign = "center";
    ctx.fillStyle = "#9aa7b7";
    ctx.font = "700 8px Cascadia Code, Consolas, monospace";
    ctx.fillText("INFEED", positions.infeed, lineY - 46);
    ctx.fillText("OUTFEED", positions.outfeed, lineY - 46);

    ctx.strokeStyle = "#637080";
    ctx.lineWidth = 7;
    ctx.beginPath();
    ctx.moveTo(positions.infeed, lineY);
    ctx.lineTo(positions.outfeed, lineY);
    ctx.stroke();
    ctx.strokeStyle = "#293746";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(positions.infeed, lineY - 7);
    ctx.lineTo(positions.outfeed, lineY - 7);
    ctx.moveTo(positions.infeed, lineY + 7);
    ctx.lineTo(positions.outfeed, lineY + 7);
    ctx.stroke();

    const simulatedTime = Number(cell.sim_elapsed_s) || 0;
    const rollerShift = this.motionAllowed ? (simulatedTime * 8) % 22 : 0;
    ctx.fillStyle = "#9aa7b7";
    for (let x = positions.infeed + 9 - rollerShift; x < positions.outfeed; x += 22) {
      if (x >= positions.infeed && x <= positions.outfeed) {
        ctx.beginPath();
        ctx.arc(x, lineY, 2.2, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    ctx.fillStyle = "#758294";
    ctx.font = "8px Cascadia Code, Consolas, monospace";
    ctx.fillText("INFEED → S1", (positions.infeed + positions.s1) / 2, lineY + 22);
    ctx.fillText("2.0 m BELT", (positions.s1 + positions.s2) / 2, lineY + 22);
    ctx.fillText("2.0 m BELT", (positions.s2 + positions.s3) / 2, lineY + 22);
    ctx.fillText("S3 → OUTFEED", (positions.s3 + positions.outfeed) / 2, lineY + 22);

    const queues = cell.queues || {};
    for (const key of STATION_KEYS) {
      const center = positions[key];
      const station = cell.stations?.[key] || {};
      const utilization = clampPercent(station.utilization_pct);
      const isFault = key === "s2" && Boolean(cell.fault_s2);
      const changing = key === "s2" && Number(station.changeover_remaining_s) > 0;
      this.drawUtilRing(ctx, center, lineY - 59, utilization, isFault ? "#ef4444" : changing ? "#f59e0b" : "#10b981");
      const boxWidth = Math.min(90, Math.max(64, (right - left) * 0.12));
      const boxHeight = 49;
      const boxX = center - boxWidth / 2;
      const boxY = lineY - 25;
      ctx.fillStyle = isFault ? "#321b21" : "#17212b";
      ctx.strokeStyle = isFault ? "#ef4444" : changing ? "#f59e0b" : "#394858";
      ctx.lineWidth = isFault || changing ? 1.6 : 1;
      ctx.fillRect(boxX, boxY, boxWidth, boxHeight);
      ctx.strokeRect(boxX, boxY, boxWidth, boxHeight);
      ctx.fillStyle = isFault ? "#ff8389" : key === "s2" ? "#f2bb57" : "#69dbb1";
      ctx.font = "700 9px Cascadia Code, Consolas, monospace";
      ctx.fillText(key.toUpperCase(), center, boxY + 16);
      ctx.fillStyle = "#c5cfda";
      ctx.font = "8px Segoe UI, sans-serif";
      const labels = { s1: "PREP", s2: "BOTTLENECK", s3: "INSPECT" };
      ctx.fillText(labels[key], center, boxY + 31);
      ctx.fillStyle = "#9ca8b7";
      ctx.font = "8px Cascadia Code, Consolas, monospace";
      ctx.fillText("Q " + safeCount(queues[key.replace("s", "q")]), center, boxY + 43);
      if (changing) {
        ctx.fillStyle = "#ffc766";
        ctx.font = "700 8px Cascadia Code, Consolas, monospace";
        ctx.fillText("TOOL CHANGEOVER", center, boxY - 9);
      }
      if (isFault) {
        ctx.fillStyle = "#ff8389";
        ctx.font = "700 8px Cascadia Code, Consolas, monospace";
        ctx.fillText("FAULT ACTIVE", center, boxY - 9);
      }
    }

    this.drawParts(ctx, cell.parts || [], positions.infeed, positions.outfeed, lineY);
    this.drawLineState(ctx, width, height, cell);
    this.drawSummary(ctx, width, height, cell);
  }

  drawUtilRing(ctx, x, y, percent, color) {
    ctx.beginPath();
    ctx.arc(x, y, 12, 0, Math.PI * 2);
    ctx.strokeStyle = "#2b3744";
    ctx.lineWidth = 3;
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(x, y, 12, -Math.PI / 2, -Math.PI / 2 + (Math.PI * 2 * percent) / 100);
    ctx.strokeStyle = color;
    ctx.lineWidth = 3;
    ctx.lineCap = "round";
    ctx.stroke();
    ctx.lineCap = "butt";
    ctx.fillStyle = "#d5dee8";
    ctx.font = "700 6px Cascadia Code, Consolas, monospace";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(Math.round(percent), x, y + 0.5);
    ctx.textBaseline = "alphabetic";
  }

  drawParts(ctx, parts, left, right, lineY) {
    if (!Array.isArray(parts) || !parts.length) return;
    const sorted = parts.filter((part) => Number.isFinite(Number(part.x_m)))
      .slice().sort((a, b) => Number(a.x_m) - Number(b.x_m));
    const spread = right - left;
    const minX = -2;
    const maxX = 6;
    sorted.forEach((part, index) => {
      const x = left + ((Number(part.x_m) - minX) / (maxX - minX)) * spread;
      const lane = (index % 3) - 1;
      const y = lineY - 13 + lane * 9;
      const type = String(part.part_type || "?");
      const color = PART_COLORS[type] || "#8b949e";
      const tag = type + "-" + String(part.part_id ?? "?");
      ctx.font = "700 8px Cascadia Code, Consolas, monospace";
      const tagWidth = Math.max(37, ctx.measureText(tag).width + 12);
      ctx.fillStyle = "#0d1117";
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.4;
      ctx.beginPath();
      ctx.roundRect(x - tagWidth / 2, y - 8, tagWidth, 16, 4);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = color;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(tag, x, y);
      ctx.textBaseline = "alphabetic";
    });
  }

  drawLineState(ctx, width, height, cell) {
    const connected = cell.plc_connected === true;
    const stopped = cell.conveyor_run !== true || cell.e_stop === true || cell.fault_s2 === true;
    const label = !connected
      ? "PLC DISCONNECTED — CELL FROZEN"
      : cell.e_stop
        ? "E-STOP ACTIVE — CELL FROZEN"
        : cell.fault_s2
          ? "S2 FAULT — CELL FROZEN"
          : stopped
            ? "CONVEYOR HALTED — CELL FROZEN"
            : "";
    if (!label) return;
    ctx.fillStyle = "#0d1117d9";
    ctx.fillRect(0, height - 30, width, 30);
    ctx.fillStyle = connected ? (cell.fault_s2 || cell.e_stop ? "#ff8588" : "#ffc66b") : "#ff8588";
    ctx.textAlign = "center";
    ctx.font = "700 9px Cascadia Code, Consolas, monospace";
    ctx.fillText(label, width / 2, height - 11);
  }

  drawSummary(ctx, width, height, cell) {
    ctx.textAlign = "right";
    ctx.fillStyle = "#9ba8b8";
    ctx.font = "9px Cascadia Code, Consolas, monospace";
    const completed = finiteText(cell.completed_parts);
    const total = finiteText(cell.total_parts);
    const elapsed = Number.isFinite(Number(cell.sim_elapsed_s)) ? Number(cell.sim_elapsed_s).toFixed(1) + " s SIM" : "—";
    ctx.fillText("COMPLETED " + completed + " / " + total + "    " + elapsed, width - 12, 20);
  }

  destroy() {
    cancelAnimationFrame(this.animationId);
    this.resizeObserver.disconnect();
  }
}

function clampPercent(value) {
  const number = Number(value);
  return Number.isFinite(number) ? Math.min(100, Math.max(0, number)) : 0;
}

function safeCount(value) {
  const number = Number(value);
  return Number.isFinite(number) ? String(Math.max(0, Math.trunc(number))) : "—";
}

function finiteText(value) {
  if (value === null || value === undefined || value === "") return "—";
  const number = Number(value);
  return Number.isFinite(number) ? String(number) : "—";
}
