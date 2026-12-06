export function drawSpeedChart(canvas, history) {
  const rect = canvas.getBoundingClientRect();
  if (!rect.width || !rect.height) return;
  const ratio = Math.min(2, window.devicePixelRatio || 1);
  canvas.width = Math.round(rect.width * ratio);
  canvas.height = Math.round(rect.height * ratio);
  const ctx = canvas.getContext("2d");
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  const width = rect.width;
  const height = rect.height;
  ctx.clearRect(0, 0, width, height);
  ctx.fillStyle = "#111821";
  ctx.fillRect(0, 0, width, height);

  const samples = Array.isArray(history) ? history.filter((row) => row && typeof row === "object") : [];
  if (!samples.length) {
    ctx.fillStyle = "#8b949e";
    ctx.textAlign = "center";
    ctx.font = "10px Cascadia Code, Consolas, monospace";
    ctx.fillText("WAITING FOR SQLITE TELEMETRY", width / 2, height / 2);
    return;
  }

  const padding = { left: 38, right: 38, top: 10, bottom: 23 };
  const plotWidth = Math.max(1, width - padding.left - padding.right);
  const plotHeight = Math.max(1, height - padding.top - padding.bottom);
  const speedValues = samples.flatMap((row) => [
    asFinite(row.active_speed_mm_s),
    asFinite(row.proposed_speed_mm_s),
  ]).filter((value) => value !== null);
  const maxSpeed = Math.max(1200, ...speedValues) * 1.04;
  const counts = samples.map((row) => asFinite(row.production_count)).filter((value) => value !== null);
  const minCount = counts.length ? Math.min(...counts) : 0;
  const maxCount = counts.length ? Math.max(...counts) : 1;
  const countRange = Math.max(1, maxCount - minCount);
  const xAt = (index) => padding.left + (samples.length <= 1 ? 0 : (index / (samples.length - 1)) * plotWidth);
  const ySpeed = (value) => padding.top + plotHeight - (value / maxSpeed) * plotHeight;
  const yCount = (value) => padding.top + plotHeight - ((value - minCount) / countRange) * plotHeight;

  // The safe band marks the existing PLC contract, while every trace comes
  // directly from SQLite telemetry rows.
  const safeTop = ySpeed(600);
  const safeBottom = ySpeed(100);
  ctx.fillStyle = "#10b98112";
  ctx.fillRect(padding.left, safeTop, plotWidth, safeBottom - safeTop);

  ctx.strokeStyle = "#2a3545";
  ctx.lineWidth = 1;
  ctx.fillStyle = "#798697";
  ctx.font = "8px Cascadia Code, Consolas, monospace";
  ctx.textAlign = "right";
  for (let tick = 0; tick <= 4; tick += 1) {
    const value = (maxSpeed * tick) / 4;
    const y = ySpeed(value);
    ctx.beginPath();
    ctx.moveTo(padding.left, y + 0.5);
    ctx.lineTo(width - padding.right, y + 0.5);
    ctx.stroke();
    ctx.fillText(String(Math.round(value)), padding.left - 5, y + 3);
  }
  ctx.textAlign = "left";
  ctx.fillText("COUNT", width - padding.right + 4, padding.top + 8);
  ctx.fillText(String(maxCount), width - padding.right + 4, padding.top + 19);
  ctx.fillText(String(minCount), width - padding.right + 4, height - padding.bottom);
  ctx.fillStyle = "#687587";
  ctx.textAlign = "center";
  ctx.fillText("SPEED mm/s", padding.left + plotWidth / 2, height - 5);

  drawTrace(ctx, samples, "active_speed_mm_s", xAt, ySpeed, "#34d399", false);
  drawTrace(ctx, samples, "proposed_speed_mm_s", xAt, ySpeed, "#f59e0b", true);
  drawTrace(ctx, samples, "production_count", xAt, yCount, "#10b981", false);
}

function drawTrace(ctx, samples, field, xAt, yAt, color, dashed) {
  ctx.beginPath();
  ctx.strokeStyle = color;
  ctx.lineWidth = field === "production_count" ? 1.5 : 2;
  ctx.setLineDash(dashed ? [5, 4] : []);
  let drawing = false;
  samples.forEach((row, index) => {
    const value = asFinite(row[field]);
    if (value === null) {
      drawing = false;
      return;
    }
    const x = xAt(index);
    const y = yAt(value);
    if (!drawing) {
      ctx.moveTo(x, y);
      drawing = true;
    } else {
      ctx.lineTo(x, y);
    }
  });
  ctx.stroke();
  ctx.setLineDash([]);
}

function asFinite(value) {
  const number = Number(value);
  return value === null || value === undefined || value === "" || !Number.isFinite(number) ? null : number;
}
