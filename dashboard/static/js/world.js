/* Geometry and one simulation tick. Port of sim/world.py. */
(function (root) {
  "use strict";
  const Logic = () => root.RobotLogic;

  function hypot(x, y) {
    return Math.hypot(x, y);
  }

  function wrap(theta) {
    return Logic().wrapAngle(theta);
  }

  function resolveStart(scenario) {
    const robot = Object.assign({}, scenario.robot);
    if (robot.face_marker !== undefined && robot.face_marker !== null) {
      const marker = scenario.markers.find((item) => Number(item.id) === Number(robot.face_marker));
      robot.theta = Math.atan2(marker.y - robot.y, marker.x - robot.x);
    }
    return { x: Number(robot.x), y: Number(robot.y), theta: Number(robot.theta) };
  }

  function rects(scenario) {
    return (scenario.obstacles || []).concat(scenario.walls || []);
  }

  function actorPosition(actor, t) {
    const path = actor.path;
    if (path.length === 1) return { x: path[0].x, y: path[0].y };
    const lengths = [];
    let total = 0;
    for (let i = 0; i < path.length - 1; i += 1) {
      const length = hypot(path[i + 1].x - path[i].x, path[i + 1].y - path[i].y);
      lengths.push(length);
      total += length;
    }
    if (total < 1e-6) return { x: path[0].x, y: path[0].y };
    let dist = (t * actor.speed) % (total * 2);
    if (dist > total) dist = total * 2 - dist;
    let walked = 0;
    for (let i = 0; i < lengths.length; i += 1) {
      const length = lengths[i];
      if (walked + length >= dist) {
        const frac = length === 0 ? 0 : (dist - walked) / length;
        return {
          x: path[i].x + (path[i + 1].x - path[i].x) * frac,
          y: path[i].y + (path[i + 1].y - path[i].y) * frac,
        };
      }
      walked += length;
    }
    return { x: path[path.length - 1].x, y: path[path.length - 1].y };
  }

  function rayRect(ox, oy, dx, dy, rect) {
    const x = rect.x;
    const y = rect.y;
    const w = rect.w;
    const h = rect.h;
    const invDx = Math.abs(dx) < 1e-12 ? 1e12 : 1 / dx;
    const invDy = Math.abs(dy) < 1e-12 ? 1e12 : 1 / dy;
    const tx1 = (x - ox) * invDx;
    const tx2 = (x + w - ox) * invDx;
    const ty1 = (y - oy) * invDy;
    const ty2 = (y + h - oy) * invDy;
    const tmin = Math.max(Math.min(tx1, tx2), Math.min(ty1, ty2));
    const tmax = Math.min(Math.max(tx1, tx2), Math.max(ty1, ty2));
    if (tmax < 0 || tmin > tmax) return null;
    const hit = tmin >= 0 ? tmin : tmax;
    return hit < 0 ? null : hit;
  }

  function rayCircle(ox, oy, dx, dy, cx, cy, radius) {
    const fx = ox - cx;
    const fy = oy - cy;
    const b = 2 * (fx * dx + fy * dy);
    const c = fx * fx + fy * fy - radius * radius;
    const disc = b * b - 4 * c;
    if (disc < 0) return null;
    const root = Math.sqrt(disc);
    const t1 = (-b - root) / 2;
    const t2 = (-b + root) / 2;
    const hit = t1 >= 0 ? t1 : t2;
    return hit < 0 ? null : hit;
  }

  function cast(ox, oy, angle, scenario, t, maxDist) {
    const dx = Math.cos(angle);
    const dy = Math.sin(angle);
    let best = null;
    for (const rect of rects(scenario)) {
      const hit = rayRect(ox, oy, dx, dy, rect);
      if (hit !== null && hit <= maxDist && (best === null || hit < best)) best = hit;
    }
    for (const actor of scenario.actors || []) {
      const pos = actorPosition(actor, t);
      const hit = rayCircle(ox, oy, dx, dy, pos.x, pos.y, actor.radius);
      if (hit !== null && hit <= maxDist && (best === null || hit < best)) best = hit;
    }
    return best;
  }

  function zoneFromDistance(distance) {
    if (distance === null || distance > 120) return 0;
    if (distance < 40) return 1;
    return (120 - distance) / 120;
  }

  function sense(pose, scenario, t, cfg) {
    const fov = (Number(cfg.FOV_DEG) * Math.PI) / 180;
    const maxRange = Number(cfg.MAX_RANGE_CM);
    const zones = {};
    let center = null;
    for (const [name, offset] of [["L", fov / 3], ["C", 0], ["R", -fov / 3]]) {
      const hit = cast(pose.x, pose.y, pose.theta + offset, scenario, t, maxRange);
      zones[name] = zoneFromDistance(hit);
      if (name === "C") center = hit;
    }
    const sensor = center === null ? { d: null, d_status: "far", age_ms: 0 } : { d: center, d_status: "ok", age_ms: 0 };
    const visible = [];
    for (const marker of scenario.markers || []) {
      const dx = marker.x - pose.x;
      const dy = marker.y - pose.y;
      const dist = hypot(dx, dy);
      let cx;
      if (dist < 8) cx = 0.5;
      else {
        const bearing = wrap(Math.atan2(dy, dx) - pose.theta);
        if (Math.abs(bearing) > fov / 2) continue;
        const occluded = cast(pose.x, pose.y, pose.theta + bearing, scenario, t, dist - 1);
        if (occluded !== null && occluded < dist - 1) continue;
        cx = Math.min(1, Math.max(0, 0.5 - bearing / fov));
      }
      visible.push({
        id: Number(marker.id),
        cx,
        dist_cm: dist,
        w: (Number(cfg.MARKER_SIZE_CM) * Number(cfg.CAM_FOCAL_PX)) / Math.max(dist, 1),
      });
    }
    let primary = null;
    if (visible.length) {
      primary = visible.slice().sort((a, b) => Math.abs(a.cx - 0.5) - Math.abs(b.cx - 0.5) || a.dist_cm - b.dist_cm)[0];
    }
    return { sensor, scene: { age_ms: 0, zones, marker: primary, markers: visible, quality_flag: false } };
  }

  function hitsRect(cx, cy, radius, rect) {
    const nx = Math.min(Math.max(cx, rect.x), rect.x + rect.w);
    const ny = Math.min(Math.max(cy, rect.y), rect.y + rect.h);
    const dx = cx - nx;
    const dy = cy - ny;
    return dx * dx + dy * dy < radius * radius;
  }

  function collisionReport(pose, scenario, t, cfg) {
    const radius = Number(cfg.ROBOT_RADIUS_CM);
    let count = 0;
    let tables = 0;
    for (const rect of rects(scenario)) {
      if (hitsRect(pose.x, pose.y, radius, rect)) {
        count += 1;
        if (rect.kind === "table") tables += 1;
      }
    }
    for (const actor of scenario.actors || []) {
      const pos = actorPosition(actor, t);
      if (hypot(pose.x - pos.x, pose.y - pos.y) < radius + actor.radius) count += 1;
    }
    return { count, tables };
  }

  function blankFirmware() {
    return { offset_ms: 0, cmd: null, estop: false, wifi_lost_since: -1, ack_seq: 0, none_since: -1 };
  }

  function firmwareOutputs(model, localMs, sensor, wifiOk, cfg) {
    const stopped = (reason) => ({ v: 0, e: 0, spin: 0, stopped: true, reason });
    if (model.estop || !(model.cmd || {}).armed) return stopped("estop");
    if (!wifiOk) {
      if (model.wifi_lost_since < 0) model.wifi_lost_since = localMs;
      if (localMs - model.wifi_lost_since > 1000) return stopped("wifi");
    } else model.wifi_lost_since = -1;
    if (!model.cmd) return stopped("no_command");
    const corrected = localMs + model.offset_ms;
    const ttl = model.cmd.ttl_ms || Number(cfg.CMD_TTL_MS);
    if (corrected - (model.cmd.issued_ms || 0) >= ttl) return stopped("ttl");
    if ((sensor.d_status || "ok") === "fault") return stopped("sensor_fault");
    let speed = Number(model.cmd.v || 0);
    const steer = Number(model.cmd.e || 0);
    const spin = Number(model.cmd.spin || 0);
    if (sensor.d_status === "ok" && sensor.d !== null && sensor.d !== undefined && Number(sensor.d) <= Number(cfg.STOP_CM)) {
      if (Math.abs(spin) < 1e-9 && speed > 0) speed = 0;
    }
    const moving = Math.abs(speed) > 1e-9 || Math.abs(spin) > 1e-9;
    return { v: speed, e: steer, spin, stopped: !moving, reason: moving ? "execute" : "idle" };
  }

  function applyCommand(model, cmd, localMs) {
    if (cmd.server_time_ms !== undefined) {
      const sample = Number(cmd.server_time_ms) - localMs;
      model.offset_ms = 0.9 * model.offset_ms + 0.1 * sample;
    }
    model.cmd = Object.assign({}, cmd);
    model.estop = !cmd.armed;
    if (cmd.cmd_seq !== undefined) model.ack_seq = cmd.cmd_seq;
  }

  function initialState(scenario, mission, cfg) {
    cfg = Logic().mergedCfg(cfg);
    return {
      pose: resolveStart(scenario),
      t_s: 0,
      now_ms: 0,
      local_ms: 0,
      dt_ms: 100,
      ctx: { avoid_latched: false, avoid_side: "", avoid_hold_until_ms: 0, clear_since_ms: -1, last_e: 0 },
      mission: JSON.parse(JSON.stringify(mission)),
      mode: { mode: "auto", armed: true, manual_v: 0, manual_spin: 0, manual_age_ms: 0 },
      fw: blankFirmware(),
      v_act: 0,
      spin_act: 0,
      cmd_seq: 0,
      auto_confirm: true,
      wifi_ok: true,
      force_sensor: null,
      latency_ms: 0,
      collisions: 0,
      table_hits: 0,
      estops: 0,
      stops: 0,
      min_clearance: 1e9,
      last_reason: "",
      events: [],
    };
  }

  function step(state, scenario, cfg) {
    cfg = Logic().mergedCfg(cfg);
    state = JSON.parse(JSON.stringify(state));
    const sensed = sense(state.pose, scenario, state.t_s, cfg);
    if (state.scene_age_ms) sensed.scene.age_ms = Number(state.scene_age_ms);
    if (state.force_sensor) sensed.sensor = Object.assign({}, state.force_sensor);
    const mission0 = state.mission || { active: false, phase: "idle", target_marker: null };
    const target = mission0.active ? mission0.target_marker : null;
    const snap = {
      marker: Logic().selectMarker(sensed.scene, target),
      confirm: false,
      estop: !state.mode.armed || state.mode.mode === "estop",
    };
    if (state.auto_confirm && mission0.phase === "awaiting_confirm") snap.confirm = true;
    const advanced = Logic().advance(mission0, snap, state.dt_ms, state.now_ms, cfg);
    const mission = advanced[0];
    const inputs = {
      sensor: sensed.sensor,
      scene: sensed.scene,
      mode: state.mode,
      mission: { active: !!mission.active, phase: mission.phase || "idle", target_marker: mission.target_marker },
      now_ms: state.now_ms,
      cfg,
    };
    const decided = Logic().decide(inputs, state.ctx);
    const payload = Object.assign({}, decided[0]);
    state.cmd_seq += 1;
    payload.cmd_seq = state.cmd_seq;
    payload.ttl_ms = Number(cfg.CMD_TTL_MS);
    payload.server_time_ms = state.now_ms;
    payload.issued_ms = state.now_ms - (state.latency_ms || 0);
    const model = state.fw;
    applyCommand(model, payload, state.local_ms);
    const executed = firmwareOutputs(model, state.local_ms, sensed.sensor, state.wifi_ok !== false, cfg);
    const dt = state.dt_ms / 1000;
    const alpha = 1 - Math.exp(-dt / 0.08);
    const half = Number(cfg.WHEEL_BASE_M) / 2;
    let leftNow = state.v_act - state.spin_act * half;
    let rightNow = state.v_act + state.spin_act * half;
    const goal = Logic().wheelSpeeds(executed.v, executed.e, executed.spin, cfg);
    leftNow += alpha * (goal[0] - leftNow);
    rightNow += alpha * (goal[1] - rightNow);
    const vAct = (leftNow + rightNow) / 2;
    const spinAct = half ? (rightNow - leftNow) / (2 * half) : 0;
    const pose = Logic().integrateWheelsCm(state.pose, leftNow, rightNow, dt, cfg);
    const t = state.t_s + dt;
    const report = collisionReport(pose, scenario, t, cfg);
    const clearance = sensed.sensor.d === null ? Number(cfg.MAX_RANGE_CM) : sensed.sensor.d;
    state.pose = pose;
    state.t_s = t;
    state.now_ms += state.dt_ms;
    state.local_ms += state.dt_ms;
    state.ctx = decided[1];
    state.mission = mission;
    state.fw = model;
    state.v_act = vAct;
    state.spin_act = spinAct;
    state.collisions += report.count;
    state.table_hits += report.tables;
    state.estops += payload.reason === "R1_ESTOP" || executed.reason === "estop" ? 1 : 0;
    state.stops += payload.reason === "R5_STOP_SPIN" ? 1 : 0;
    state.min_clearance = Math.min(state.min_clearance, clearance);
    state.last_reason = payload.reason;
    state.last_executed = executed;
    state.events = advanced[1];
    return state;
  }

  root.RobotWorld = { resolveStart, sense, step, initialState, cast, actorPosition };
})(typeof globalThis !== "undefined" ? globalThis : this);
