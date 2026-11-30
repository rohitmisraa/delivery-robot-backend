/* Pure view-model helpers for the simulator. No DOM, no canvas, no driving logic. */
(function (root) {
  "use strict";

  const TERMINAL = ["done", "failed", "halted", "cancelled"];

  function clamp(value, lo, hi) {
    return Math.min(hi, Math.max(lo, value));
  }

  function markerName(scenario, id) {
    if (id === null || id === undefined) return "";
    const marker = ((scenario && scenario.markers) || []).find((item) => Number(item.id) === Number(id));
    return marker ? marker.name || "Marker " + marker.id : "Marker " + id;
  }

  function steps(mission) {
    return (mission && mission.steps) || [];
  }

  function currentStep(mission) {
    const list = steps(mission);
    const index = Number((mission && mission.index) || 0);
    return index >= 0 && index < list.length ? list[index] : null;
  }

  /*
   * Tray contents come only from where the mission is. Nothing here changes behaviour.
   *   delivery:  loaded at the pass, unloading during the table dwell, empty on the way home.
   *   transport: empty to the pickup, loading while awaiting confirm, loaded to the drop,
   *              unloading during the drop dwell, empty on the way home.
   */
  function trayState(mission) {
    const empty = { state: "empty", level: 0, cargo: false, text: "Tray empty" };
    if (!mission || !mission.type || mission.phase === "idle") return empty;
    const phase = mission.phase;
    if (TERMINAL.indexOf(phase) >= 0) {
      if (phase === "done") return empty;
      return stateFromIndex(mission, true);
    }
    return stateFromIndex(mission, false);
  }

  function stateFromIndex(mission, frozen) {
    const index = Number(mission.index || 0);
    const loaded = { state: "loaded", level: 1, cargo: true, text: "Carrying cargo" };
    const empty = { state: "empty", level: 0, cargo: false, text: "Tray empty" };
    const step = currentStep(mission);
    const dwellTotal = step && step.dwell_ms ? Number(step.dwell_ms) : 1000;
    const dwellLevel = clamp(Number(mission.dwell_left_ms || 0) / Math.max(dwellTotal, 1), 0, 1);
    if (mission.type === "delivery") {
      if (index === 0) return loaded;
      if (index === 1) {
        if (frozen) return loaded;
        return { state: "unloading", level: dwellLevel, cargo: true, text: "Serving the table" };
      }
      return empty;
    }
    if (mission.type === "transport") {
      if (index === 0) return empty;
      if (index === 1) return { state: "loading", level: 0.5, cargo: true, text: "Loading at pickup" };
      if (index === 2) return loaded;
      if (index === 3) {
        if (frozen) return loaded;
        return { state: "unloading", level: dwellLevel, cargo: true, text: "Unloading at drop" };
      }
      return empty;
    }
    return empty;
  }

  function stepTitle(mission, scenario) {
    const step = currentStep(mission);
    if (!step) return "";
    const name = markerName(scenario, step.marker_id);
    if (step.kind === "go") return "Go to " + name;
    if (step.kind === "wait_confirm") return "Confirm load at " + name;
    if (step.kind === "wait_dwell") return "Hold at " + name;
    return name;
  }

  /* One line a person can read: what the robot is doing right now. */
  function statusLine(mission, scenario, opts) {
    opts = opts || {};
    if (opts.estop) return { label: "E-STOP latched", tone: "danger", detail: "Motors are stopped. Re-arm to continue." };
    if (opts.manual) return { label: "Manual drive", tone: "warn", detail: "WASD or the pad drives. Auto is paused." };
    if (!mission || !mission.type || mission.phase === "idle") {
      return { label: "Idle", tone: "muted", detail: "Pick a place or press Play." };
    }
    const target = markerName(scenario, mission.target_marker);
    const phase = mission.phase;
    const seconds = (Number(mission.dwell_left_ms || 0) / 1000).toFixed(1);
    const map = {
      assigned: { label: "Starting", tone: "info", detail: "Looking for " + target },
      moving: { label: "Driving to " + target, tone: "ok", detail: "Following the marker" },
      searching: { label: "Searching for " + target, tone: "warn", detail: "Turning to find the marker" },
      returning: { label: "Returning to " + target, tone: "ok", detail: "Heading back" },
      awaiting_confirm: { label: "Waiting for confirm at " + target, tone: "info", detail: "Load the tray" },
      dwelling: { label: "At " + target, tone: "info", detail: "Holding " + seconds + " s" },
      paused: { label: "Paused", tone: "warn", detail: "Mission paused" },
      done: { label: "Arrived and finished", tone: "ok", detail: "Mission complete" },
      failed: { label: "Gave up", tone: "danger", detail: mission.result === "search_timeout" ? "Could not find " + target : "Mission failed" },
      halted: { label: "Halted by E-STOP", tone: "danger", detail: "Mission stopped" },
      cancelled: { label: "Cancelled", tone: "muted", detail: "Mission cancelled" },
    };
    return map[phase] || { label: phase, tone: "muted", detail: "" };
  }

  /* Green when clear, amber when partly blocked, red when the zone is blocked. */
  function zoneColor(score) {
    const s = clamp(Number(score) || 0, 0, 1);
    let r;
    let g;
    let b;
    if (s < 0.5) {
      const f = s / 0.5;
      r = Math.round(34 + (245 - 34) * f);
      g = Math.round(197 + (158 - 197) * f);
      b = Math.round(94 + (11 - 94) * f);
    } else {
      const f = (s - 0.5) / 0.5;
      r = Math.round(245 + (239 - 245) * f);
      g = Math.round(158 + (68 - 158) * f);
      b = Math.round(11 + (68 - 11) * f);
    }
    const a = 0.1 + 0.32 * s;
    return { r, g, b, a, css: "rgba(" + r + "," + g + "," + b + "," + a.toFixed(3) + ")", solid: "rgb(" + r + "," + g + "," + b + ")" };
  }

  /*
   * The camera sees three equal slices of the field of view. Angles are world radians,
   * counter-clockwise positive, so the left slice is the one with the larger angle.
   */
  function coneSectors(pose, scene, cfg) {
    const fov = (Number(cfg.FOV_DEG) * Math.PI) / 180;
    const third = fov / 3;
    const zones = (scene && scene.zones) || { L: 0, C: 0, R: 0 };
    const base = Number(pose.theta);
    return [
      { name: "L", a0: base + third / 2, a1: base + fov / 2, score: Number(zones.L || 0) },
      { name: "C", a0: base - third / 2, a1: base + third / 2, score: Number(zones.C || 0) },
      { name: "R", a0: base - fov / 2, a1: base - third / 2, score: Number(zones.R || 0) },
    ].map((sector) => Object.assign(sector, { color: zoneColor(sector.score) }));
  }

  function wrap(theta) {
    let t = theta % (Math.PI * 2);
    if (t > Math.PI) t -= Math.PI * 2;
    else if (t <= -Math.PI) t += Math.PI * 2;
    return t;
  }

  /* Smooth the 10 Hz plant ticks into a 60 Hz picture. f is 0 to 1 between two poses. */
  function lerpPose(a, b, f) {
    if (!a) return b;
    if (!b) return a;
    const k = clamp(f, 0, 1);
    return {
      x: a.x + (b.x - a.x) * k,
      y: a.y + (b.y - a.y) * k,
      theta: wrap(a.theta + wrap(b.theta - a.theta) * k),
    };
  }

  function wheelSpin(vActCmPerS, spinActRadPerS, wheelBaseCm) {
    const half = Number(wheelBaseCm) / 2;
    return { left: vActCmPerS - spinActRadPerS * half, right: vActCmPerS + spinActRadPerS * half };
  }

  /* Which markers the robot can pick as a destination, and what each one means. */
  function destinations(scenario, homeId) {
    const home = homeId === undefined ? 0 : homeId;
    return ((scenario && scenario.markers) || []).map((marker) => ({
      id: Number(marker.id),
      name: marker.name || "Marker " + marker.id,
      role: marker.role || "",
      home: Number(marker.id) === Number(home),
      x: marker.x,
      y: marker.y,
    }));
  }

  function presetFor(scenario) {
    const theme = (scenario && scenario.theme) || (scenario && scenario.name);
    if (theme === "restaurant") {
      return { label: "Restaurant delivery x3", type: "delivery", markers: [4], repeat: 3 };
    }
    return { label: "Factory transport x3", type: "transport", markers: [1, 2], repeat: 3 };
  }

  /* Pass or fail wording that matches the S1 and S2 software trials. */
  function outcome(snapshot, scenario) {
    const trips = snapshot.trips || [];
    const done = trips.filter((trip) => trip.phase === "done").length;
    const planned = snapshot.planned || trips.length;
    const theme = (scenario && scenario.theme) || "";
    const hitsTables = theme === "restaurant";
    const clean = snapshot.collisions === 0 && (!hitsTables || snapshot.table_hits === 0) && snapshot.estops === 0;
    const finished = planned > 0 && trips.length >= planned;
    let verdict = "running";
    if (!planned) verdict = "none";
    else if (finished) verdict = done === planned && clean ? "pass" : "fail";
    else if (!clean) verdict = "fail";
    return {
      done,
      planned,
      verdict,
      label: hitsTables ? "S2 restaurant" : "S1 factory",
      detail: done + "/" + planned + " trips, " + snapshot.collisions + " collisions" + (hitsTables ? ", " + snapshot.table_hits + " table hits" : ""),
    };
  }

  const api = {
    markerName,
    currentStep,
    trayState,
    stepTitle,
    statusLine,
    zoneColor,
    coneSectors,
    lerpPose,
    wheelSpin,
    destinations,
    presetFor,
    outcome,
  };
  root.RobotSimView = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
