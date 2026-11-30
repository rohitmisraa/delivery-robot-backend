(function () {
  "use strict";
  const Logic = () => globalThis.RobotLogic;
  const World = () => globalThis.RobotWorld;
  const View = () => globalThis.RobotSimView;
  const Draw = () => globalThis.RobotSimRender;
  const Client = () => globalThis.RobotClient;
  const cfg = () => globalThis.SHARED_CONFIG;
  const $ = (id) => document.getElementById(id);

  const DT = 100;
  const DWELL_MS = 2500;
  const TERMINAL = ["done", "failed", "halted", "cancelled"];
  const SEEKING = ["assigned", "moving", "searching", "returning"];
  const DOT = { ok: "bg-emerald-400", info: "bg-sky-400", warn: "bg-amber-400", danger: "bg-red-500", muted: "bg-slate-500" };
  const VERDICT = {
    pass: "border-emerald-500/60 bg-emerald-500/15 text-emerald-200",
    fail: "border-red-500/60 bg-red-500/15 text-red-200",
    running: "border-cyan-500/60 bg-cyan-500/15 text-cyan-200",
    none: "border-slate-600 text-slate-300",
  };

  const canvas = $("world");
  const camera = $("camera");
  const renderer = Draw().create(canvas);

  let scenario = null;
  let state = null;
  let prevPose = null;
  let estimate = null;
  let trail = [];
  let estimateTrail = [];
  let trips = [];
  let queue = [];
  let current = null;
  let planned = 0;
  let baseline = { collisions: 0, table_hits: 0, estops: 0 };
  let running = false;
  let manual = false;
  let latched = false;
  let acc = 0;
  let lastTime = performance.now();
  let lastPanel = 0;
  let faultUntil = -1;
  let tripStart = 0;
  let missionSeq = 0;
  let hover = null;
  let route = [];
  let serverBusy = false;
  const keys = {};

  /* ---------- scenario and world ---------- */

  async function loadScenario(name) {
    if (globalThis.SIM_SCENARIOS && globalThis.SIM_SCENARIOS[name]) return JSON.parse(JSON.stringify(globalThis.SIM_SCENARIOS[name]));
    const response = await fetch("/sim/scenarios/" + name + ".json", { credentials: "same-origin" });
    if (!response.ok) throw new Error("room " + name + " is unavailable");
    return response.json();
  }

  function idleMission() {
    return {
      id: "", type: "", steps: [], index: 0, phase: "idle", target_marker: null, dwell_left_ms: 0, search_left_ms: 0,
      arrive_count: 0, active: false, loop: false, paused_from: "", result: "", updated_ms: 0,
    };
  }

  function counters() {
    return { collisions: state.collisions, table_hits: state.table_hits, estops: state.estops };
  }

  function resetWorld() {
    state = World().initialState(scenario, idleMission());
    prevPose = Object.assign({}, state.pose);
    estimate = Object.assign({}, state.pose);
    trail = [];
    estimateTrail = [];
    trips = [];
    queue = [];
    current = null;
    planned = 0;
    baseline = counters();
    running = false;
    manual = false;
    latched = false;
    acc = 0;
    faultUntil = -1;
    renderer.resetWheels();
    syncControls();
  }

  function startSpec(spec) {
    const mission = Logic().makeMission(spec.type, spec.markers, state.now_ms, DWELL_MS, null, spec.type + "-" + missionSeq, undefined, !!spec.loop);
    missionSeq += 1;
    state.mission = mission;
    current = spec;
    tripStart = state.t_s;
  }

  function clearTrails() {
    trail = [];
    estimateTrail = [];
    estimate = Object.assign({}, state.pose);
  }

  function runPreset() {
    if (!scenario) return;
    resetWorld();
    const preset = View().presetFor(scenario);
    planned = preset.repeat;
    for (let i = 0; i < preset.repeat; i += 1) queue.push(Object.assign({}, preset, { label: "Trip " + (i + 1) }));
    startSpec(queue.shift());
    running = true;
    syncControls();
  }

  function freeDrive(spec) {
    if (!state) return;
    if (latched) {
      Client().toast("E-STOP is latched. Hold re-arm first.", "error");
      return;
    }
    if (manual) setManual(false);
    planned = 0;
    trips = [];
    queue = [];
    baseline = counters();
    clearTrails();
    startSpec(spec);
    running = true;
    syncControls();
  }

  function goTo(id) {
    const name = View().markerName(scenario, id);
    freeDrive({ type: "goto", markers: [id], label: "Go to " + name });
  }

  function finishIfNeeded() {
    const mission = state.mission;
    if (!current || !mission || TERMINAL.indexOf(mission.phase) < 0) return;
    trips.push({ phase: mission.phase, seconds: state.t_s - tripStart, label: current.label || mission.type, result: mission.result });
    current = null;
    if (mission.phase !== "done") queue = [];
    if (queue.length) startSpec(queue.shift());
    else {
      running = false;
      state.v_act = 0;
      state.spin_act = 0;
      state.last_executed = { v: 0, e: 0, spin: 0 };
    }
    syncControls();
  }

  /* ---------- manual drive and E-STOP ---------- */

  function manualFromKeys() {
    if (!state || state.mode.mode !== "manual") return;
    let v = 0;
    let spin = 0;
    if (keys.w || keys.arrowup) v += 0.2;
    if (keys.s || keys.arrowdown) v -= 0.2;
    if (keys.a || keys.arrowleft) spin += 0.6;
    if (keys.d || keys.arrowright) spin -= 0.6;
    state.mode.manual_v = v;
    state.mode.manual_spin = spin;
    state.mode.manual_age_ms = 0;
  }

  function setManual(on) {
    if (!state) return;
    manual = on;
    if (latched) {
      syncControls();
      return;
    }
    state.mode = { mode: on ? "manual" : "auto", armed: true, manual_v: 0, manual_spin: 0, manual_age_ms: 0 };
    const mission = state.mission;
    if (on && mission && mission.active && mission.phase !== "paused") {
      mission.paused_from = mission.phase;
      mission.phase = "paused";
    } else if (!on && mission && mission.phase === "paused") {
      mission.phase = mission.paused_from || "moving";
      mission.paused_from = "";
    }
    if (on) running = true;
    syncControls();
  }

  function simEstop() {
    if (!state) return;
    latched = true;
    state.mode = { mode: "estop", armed: false, manual_v: 0, manual_spin: 0, manual_age_ms: 0 };
    Client().toast("E-STOP latched in the simulator. Hold re-arm for 1 second.", "error");
    if (!running) stepOnce();
    syncControls();
  }

  function rearm() {
    if (!state || !latched) return;
    latched = false;
    manual = false;
    state.mode = { mode: "auto", armed: true, manual_v: 0, manual_spin: 0, manual_age_ms: 0 };
    state.mission = idleMission();
    queue = [];
    current = null;
    running = false;
    Client().toast("Simulator re-armed.", "ok");
    syncControls();
  }

  /* ---------- one tick ---------- */

  function applyFaults() {
    state.latency_ms = Number($("fault-latency").value || 0);
    state.scene_age_ms = Number($("fault-scene").value || 0);
    state.wifi_ok = !$("fault-wifi").checked;
    state.force_sensor = state.t_s < faultUntil ? { d: null, d_status: "fault", age_ms: 0 } : null;
  }

  async function postServer() {
    const token = $("sim-token").value.trim();
    if (!$("sim-server").checked || !token || !state || serverBusy) return;
    serverBusy = true;
    const sensed = World().sense(state.pose, scenario, state.t_s, cfg());
    try {
      const response = await fetch("/sensor", {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: "Bearer " + token, "X-Proto-Version": "1" },
        body: JSON.stringify({
          seq: state.cmd_seq, d: sensed.sensor.d, d_status: sensed.sensor.d_status, ack_seq: state.cmd_seq,
          cfg: globalThis.CONFIG_HASH, fw: "sim-page", scene: sensed.scene,
        }),
      });
      const payload = await response.json();
      $("sim-server-note").textContent = payload.ok ? "Server answered: " + payload.data.reason : "Server refused: " + payload.error.code;
    } catch (err) {
      $("sim-server-note").textContent = "Server unreachable.";
    }
    serverBusy = false;
  }

  function stepOnce() {
    applyFaults();
    manualFromKeys();
    prevPose = Object.assign({}, state.pose);
    state = World().step(state, scenario);
    const executed = state.last_executed || { v: 0, e: 0, spin: 0 };
    estimate = Logic().integrateCm(estimate, executed.v, executed.e, executed.spin, state.dt_ms / 1000);
    trail.push(Object.assign({}, state.pose));
    estimateTrail.push(Object.assign({}, estimate));
    if (trail.length > 700) {
      trail.shift();
      estimateTrail.shift();
    }
    finishIfNeeded();
    postServer();
  }

  /* ---------- picture ---------- */

  function wheelCm() {
    const half = Number(cfg().WHEEL_BASE_M) / 2;
    return { left: (state.v_act - state.spin_act * half) * 100, right: (state.v_act + state.spin_act * half) * 100 };
  }

  function statusFor() {
    return View().statusLine(state.mission, scenario, { estop: latched, manual });
  }

  function draw(now, simDt) {
    if (!scenario || !state) {
      renderer.draw({ scenario: null, cfg: cfg() });
      return;
    }
    const alpha = running ? acc / DT : 1;
    const pose = View().lerpPose(prevPose, state.pose, alpha);
    const t = state.t_s + (running ? acc / 1000 : 0);
    const sensed = World().sense(pose, scenario, t, cfg());
    const sensor = state.force_sensor || sensed.sensor;
    const mission = state.mission || idleMission();
    const status = statusFor();
    renderer.draw({
      scenario, cfg: cfg(), pose, t, time: now / 1000, dt: simDt, wheels: wheelCm(),
      scene: sensed.scene, sensor, trail, estimateTrail, estimate,
      showEstimate: $("show-estimate").checked, showSensors: $("show-sensors").checked,
      targetId: mission.target_marker, targetActive: !!mission.active && SEEKING.indexOf(mission.phase) >= 0,
      searching: mission.phase === "searching" && !latched,
      tray: View().trayState(mission), tone: status.tone, pill: "",
      estop: latched, manual, hoverMarker: hover,
    });
    Draw().drawCamera(camera, { scene: sensed.scene, sensor, cfg: cfg(), targetId: mission.target_marker });
  }

  /* ---------- panels and controls ---------- */

  function setText(id, value) {
    const node = $(id);
    if (node && node.textContent !== value) node.textContent = value;
  }

  function describeMission(mission) {
    if (!mission || !mission.type) return "No mission";
    const names = (mission.steps || []).filter((s) => s.kind === "go").map((s) => View().markerName(scenario, s.marker_id));
    if (mission.type === "transport") return "Transport: " + names.slice(0, 2).join(" to ");
    if (mission.type === "delivery") return "Delivery to " + names[0];
    if (mission.type === "goto") return "Go to " + names.join(", then ") + (mission.loop ? " (loop)" : "");
    return mission.type;
  }

  function updatePanels() {
    if (!state || !scenario) return;
    const mission = state.mission || idleMission();
    const status = statusFor();
    $("sim-status-dot").className = "h-2.5 w-2.5 shrink-0 rounded-full " + (DOT[status.tone] || DOT.muted);
    setText("sim-status-label", status.label);
    setText("sim-status-detail", status.detail);
    setText("sim-time", state.t_s.toFixed(1));
    setText("m-plan", describeMission(mission));
    const stepCount = (mission.steps || []).length;
    setText("m-step", stepCount ? Math.min(mission.index + 1, stepCount) + " of " + stepCount + ": " + View().stepTitle(mission, scenario) : "-");
    setText("m-phase", mission.phase);
    setText("m-tray", View().trayState(mission).text);

    const sensed = World().sense(state.pose, scenario, state.t_s, cfg());
    const sensor = state.force_sensor || sensed.sensor;
    const stop = Number(cfg().STOP_CM);
    setText("s-stop", String(stop));
    if (sensor.d_status === "fault") setText("s-echo", "sensor fault");
    else setText("s-echo", sensor.d === null || sensor.d === undefined ? "no echo" : Math.round(sensor.d) + " cm");
    const echo = $("s-echo-bar");
    const dist = sensor.d === null || sensor.d === undefined ? 0 : Math.min(Number(sensor.d), 200);
    echo.style.width = (dist / 200) * 100 + "%";
    echo.style.backgroundColor = sensor.d !== null && sensor.d !== undefined && sensor.d <= stop ? "#ef4444" : "#06b6d4";
    ["L", "C", "R"].forEach((name) => {
      const score = Number(sensed.scene.zones[name] || 0);
      const bar = $("z-" + name);
      bar.style.height = Math.round(score * 100) + "%";
      bar.style.backgroundColor = View().zoneColor(score).solid;
      setText("zv-" + name, Math.round(score * 100) + "%");
    });
    setText("s-reason", state.last_reason || "-");

    const speed = state.v_act * 100;
    setText("r-speed", speed.toFixed(0) + " cm/s" + (Math.abs(state.spin_act) > 0.05 ? ", turning" : ""));
    const deg = (state.pose.theta * 180) / Math.PI;
    setText("r-truth", Math.round(state.pose.x) + ", " + Math.round(state.pose.y) + " cm, " + Math.round(deg) + "\u00b0");
    const edeg = (estimate.theta * 180) / Math.PI;
    setText("r-est", Math.round(estimate.x) + ", " + Math.round(estimate.y) + " cm, " + Math.round(edeg) + "\u00b0");
    setText("r-drift", Math.hypot(estimate.x - state.pose.x, estimate.y - state.pose.y).toFixed(1) + " cm");

    updateOutcome();
  }

  function updateOutcome() {
    const here = counters();
    const snapshot = {
      trips, planned,
      collisions: here.collisions - baseline.collisions,
      table_hits: here.table_hits - baseline.table_hits,
      estops: here.estops - baseline.estops,
    };
    const result = View().outcome(snapshot, scenario);
    const verdict = $("o-verdict");
    const key = planned ? result.verdict : "none";
    verdict.className = "rounded-full border px-2 py-0.5 text-xs font-semibold " + VERDICT[key];
    if (planned) {
      setText("o-label", result.label);
      setText("o-verdict", result.verdict === "pass" ? "PASS" : result.verdict === "fail" ? "FAIL" : "running");
      setText("o-detail", result.detail + ", " + snapshot.estops + " e-stop ticks");
    } else {
      setText("o-label", "Free drive");
      setText("o-verdict", trips.length ? trips.length + (trips.length === 1 ? " run" : " runs") : "no run yet");
      setText("o-detail", snapshot.collisions + " collisions" + (scenario.theme === "restaurant" ? ", " + snapshot.table_hits + " table hits" : "") + ", " + snapshot.estops + " e-stop ticks");
    }
    const list = $("o-trips");
    const signature = trips.map((trip) => trip.label + trip.phase + trip.seconds.toFixed(1)).join("|");
    if (list.dataset.sig !== signature) {
      list.dataset.sig = signature;
      list.textContent = "";
      trips.forEach((trip) => {
        const item = document.createElement("li");
        item.className = "flex justify-between rounded bg-slate-950 px-2 py-1";
        const left = document.createElement("span");
        left.className = trip.phase === "done" ? "text-emerald-300" : "text-red-300";
        left.textContent = trip.label + ": " + (trip.phase === "done" ? "done" : trip.result || trip.phase);
        const right = document.createElement("span");
        right.className = "font-mono text-slate-400";
        right.textContent = trip.seconds.toFixed(1) + " s";
        item.append(left, right);
        list.append(item);
      });
    }
  }

  function syncControls() {
    const playing = running && !latched;
    $("sim-play").textContent = playing ? "Pause" : state && state.mission && state.mission.active ? "Resume" : "Play";
    $("sim-status").classList.toggle("border-red-500", latched);
    const auto = $("sim-auto");
    const man = $("sim-manual");
    auto.setAttribute("aria-pressed", String(!manual));
    man.setAttribute("aria-pressed", String(manual));
    auto.className = "flex-1 rounded-lg border px-3 py-2 text-sm " + (!manual ? "border-cyan-500/60 bg-cyan-500/15 text-cyan-100" : "border-slate-700 text-slate-200");
    man.className = "flex-1 rounded-lg border px-3 py-2 text-sm " + (manual ? "border-amber-500/60 bg-amber-500/15 text-amber-100" : "border-slate-700 text-slate-200");
    $("pad").classList.toggle("opacity-50", !manual);
    setText("sim-mode", latched ? "E-STOP" : manual ? "Manual" : "Auto");
    $("sim-mode").className = "rounded-full border px-2.5 py-1 text-xs " + (latched ? "border-red-500/60 text-red-200" : manual ? "border-amber-500/60 text-amber-200" : "border-slate-700 text-slate-300");
    $("estop-card").classList.toggle("hidden", !latched);
    $("route-go").disabled = !route.length;
  }

  function renderChips() {
    const chips = $("dest-chips");
    chips.textContent = "";
    const select = $("route-add");
    select.textContent = "";
    View().destinations(scenario, cfg().HOME_MARKER_ID).forEach((dest) => {
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.marker = String(dest.id);
      button.className = "flex items-center gap-2 rounded-full border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100 hover:border-cyan-500 hover:bg-slate-800";
      const dot = document.createElement("span");
      dot.className = "h-2 w-2 rounded-full " + (dest.home ? "bg-emerald-400" : dest.role === "drop" ? "bg-amber-400" : dest.role === "pickup" ? "bg-sky-400" : "bg-teal-400");
      const label = document.createElement("span");
      label.textContent = (dest.home ? "Return to " : "Go to ") + dest.name;
      button.append(dot, label);
      button.addEventListener("click", () => {
        goTo(dest.id);
        button.blur();
      });
      chips.append(button);
      const option = document.createElement("option");
      option.value = String(dest.id);
      option.textContent = dest.name;
      select.append(option);
    });
    const preset = View().presetFor(scenario);
    $("preset-run").textContent = "Run " + preset.label.replace(" x3", "") + " x" + preset.repeat;
    renderRoute();
  }

  function renderRoute() {
    const list = $("route-list");
    list.textContent = "";
    if (!route.length) {
      const hint = document.createElement("span");
      hint.className = "text-slate-500";
      hint.textContent = "Add stops, then drive them in order. Shift-click a marker to add it.";
      list.append(hint);
    }
    route.forEach((id, index) => {
      const chip = document.createElement("button");
      chip.type = "button";
      chip.className = "rounded-full border border-slate-700 bg-slate-950 px-2 py-1 text-slate-200 hover:border-red-400";
      chip.textContent = index + 1 + ". " + View().markerName(scenario, id) + "  \u2715";
      chip.title = "Remove this stop";
      chip.addEventListener("click", () => {
        route.splice(index, 1);
        renderRoute();
        syncControls();
      });
      list.append(chip);
    });
    $("route-go").disabled = !route.length;
  }

  /* ---------- wiring ---------- */

  function blurAfter(node, handler) {
    node.addEventListener("click", () => {
      handler();
      node.blur();
    });
  }

  blurAfter($("sim-play"), () => {
    if (!state) return;
    if (latched) {
      Client().toast("E-STOP is latched. Hold re-arm first.", "error");
      return;
    }
    if (running) running = false;
    else if (state.mission && state.mission.active) running = true;
    else runPreset();
    syncControls();
  });
  blurAfter($("sim-step"), () => {
    if (state) stepOnce();
  });
  blurAfter($("sim-reset"), () => {
    if (!scenario) return;
    resetWorld();
  });
  blurAfter($("preset-run"), () => {
    if (latched) {
      Client().toast("E-STOP is latched. Hold re-arm first.", "error");
      return;
    }
    runPreset();
  });
  blurAfter($("route-add-btn"), () => {
    const id = Number($("route-add").value);
    if (!Number.isNaN(id)) {
      route.push(id);
      renderRoute();
    }
  });
  blurAfter($("route-clear"), () => {
    route = [];
    renderRoute();
  });
  blurAfter($("route-go"), () => {
    if (!route.length) return;
    freeDrive({ type: "goto", markers: route.slice(), loop: $("route-loop").checked, label: "Route" });
  });
  blurAfter($("sim-auto"), () => setManual(false));
  blurAfter($("sim-manual"), () => setManual(true));
  blurAfter($("fault-sensor"), () => {
    if (state) faultUntil = state.t_s + 1;
  });
  blurAfter($("fault-clear"), () => {
    $("fault-latency").value = "0";
    $("fault-scene").value = "0";
    $("fault-wifi").checked = false;
    faultUntil = -1;
  });

  let rearmTimer = null;
  const rearmButton = $("sim-rearm");
  rearmButton.addEventListener("pointerdown", () => {
    rearmTimer = setTimeout(rearm, 1000);
  });
  ["pointerup", "pointerleave", "pointercancel"].forEach((name) => rearmButton.addEventListener(name, () => clearTimeout(rearmTimer)));
  rearmButton.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.repeat) rearmTimer = setTimeout(rearm, 1000);
  });
  rearmButton.addEventListener("keyup", () => clearTimeout(rearmTimer));

  $("sim-speed").addEventListener("change", () => $("sim-speed").blur());

  document.querySelectorAll("#pad [data-key]").forEach((button) => {
    const key = button.dataset.key;
    button.addEventListener("pointerdown", () => { keys[key] = true; });
    ["pointerup", "pointerleave", "pointercancel"].forEach((name) => button.addEventListener(name, () => { keys[key] = false; }));
  });
  document.addEventListener("keydown", (event) => {
    if (document.body.dataset.page !== "sim") return;
    if (event.target && /INPUT|TEXTAREA|SELECT/.test(event.target.tagName)) return;
    const key = event.key.toLowerCase();
    keys[key] = true;
    if (manual && key.indexOf("arrow") === 0) event.preventDefault();
  });
  document.addEventListener("keyup", (event) => { keys[event.key.toLowerCase()] = false; });
  window.addEventListener("blur", () => { Object.keys(keys).forEach((key) => { keys[key] = false; }); });

  canvas.addEventListener("pointermove", (event) => {
    const rect = canvas.getBoundingClientRect();
    hover = renderer.pickMarker(event.clientX - rect.left, event.clientY - rect.top);
    canvas.style.cursor = hover === null ? "default" : "pointer";
  });
  canvas.addEventListener("pointerleave", () => { hover = null; });
  canvas.addEventListener("click", (event) => {
    const rect = canvas.getBoundingClientRect();
    const id = renderer.pickMarker(event.clientX - rect.left, event.clientY - rect.top);
    if (id === null) return;
    if (event.shiftKey) {
      route.push(id);
      renderRoute();
      syncControls();
    } else goTo(id);
  });

  $("scenario").addEventListener("change", async () => {
    try {
      scenario = await loadScenario($("scenario").value);
    } catch (err) {
      Client().toast(err.message, "error");
      return;
    }
    route = [];
    resetWorld();
    renderChips();
    $("scenario").blur();
  });

  Client().hooks.estop = simEstop;

  function loop(now) {
    const realDt = Math.min((now - lastTime) / 1000, 0.1);
    lastTime = now;
    let simDt = 0;
    if (state && running && !latched) {
      const speed = Number($("sim-speed").value || 1);
      acc += realDt * speed * 1000;
      let guard = 0;
      while (running && acc >= DT && guard < 60) {
        acc -= DT;
        stepOnce();
        guard += 1;
      }
      if (guard >= 60) acc = 0;
      simDt = realDt * speed;
    } else if (state && latched && running) {
      acc += realDt * 1000;
      while (acc >= DT) {
        acc -= DT;
        stepOnce();
      }
    }
    draw(now, simDt);
    if (now - lastPanel > 200) {
      lastPanel = now;
      updatePanels();
    }
    requestAnimationFrame(loop);
  }

  async function boot() {
    const wanted = new URLSearchParams(location.search).get("room");
    const name = wanted === "restaurant" ? "restaurant" : $("scenario").value;
    $("scenario").value = name;
    try {
      scenario = await loadScenario(name);
    } catch (err) {
      Client().toast(err.message, "error");
      return;
    }
    resetWorld();
    renderChips();
    updatePanels();
  }

  globalThis.RobotSimPage = {
    snapshot: () => ({ state, trips, planned, running, latched, manual, trail: trail.length, estimate }),
    runPreset,
    goTo,
  };
  boot();
  requestAnimationFrame(loop);
})();
