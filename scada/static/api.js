async function requestJson(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {
      Accept: "application/json",
      ...(options.body ? { "Content-Type": "application/json" } : {}),
      ...(options.headers || {}),
    },
  });
  let payload;
  try {
    payload = await response.json();
  } catch {
    throw new Error("The SCADA gateway returned a non-JSON response.");
  }
  if (!response.ok || payload?.ok === false) {
    throw new Error(payload?.error || "The SCADA request failed (HTTP " + response.status + ").");
  }
  return payload;
}

function post(path, body) {
  return requestJson(path, {
    method: "POST",
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
}

export const api = Object.freeze({
  start: () => post("/api/plc/start"),
  stop: () => post("/api/plc/stop"),
  estop: (active) => post("/api/plc/estop", { active }),
  faultS2: (active) => post("/api/plc/fault-s2", { active }),
  proposeSpeed: (speed_mm_s) => post("/api/plc/speed", { speed_mm_s }),
  controlCell: (body) => post("/api/cell/control", body),
  runOptimizer: (method, fault_s2, apply_to_plc) =>
    post("/api/optimizer/run", { method, fault_s2, apply_to_plc }),
  runExp4: () => post("/api/exp4/run"),
  experiments: () => requestJson("/api/experiments"),
});
