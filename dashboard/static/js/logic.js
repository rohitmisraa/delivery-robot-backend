/* Hand port of server/logic and server/core motion. Parity is checked against tests/vectors/golden.json. */
(function (root) {
  "use strict";

  function clamp(value, lo, hi) {
    if (value < lo) return lo;
    if (value > hi) return hi;
    return value;
  }

  function mergedCfg(raw) {
    const cfg = Object.assign({}, root.SHARED_CONFIG || {});
    if (raw) Object.assign(cfg, raw);
    return cfg;
  }

  function ctxFrom(raw) {
    const data = raw || {};
    const clear = data.clear_since_ms;
    return {
      avoid_latched: !!data.avoid_latched,
      avoid_side: data.avoid_side || "",
      avoid_hold_until_ms: data.avoid_hold_until_ms || 0,
      clear_since_ms: clear === undefined || clear === null ? -1 : clear,
      last_e: data.last_e || 0,
    };
  }

  function zonesOf(scene) {
    if (!scene || !scene.zones) return null;
    const z = scene.zones;
    if (z.L === undefined || z.C === undefined || z.R === undefined) return null;
    const nums = [Number(z.L), Number(z.C), Number(z.R)];
    if (nums.some((n) => Number.isNaN(n))) return null;
    return nums;
  }

  function sceneFresh(scene, staleMs) {
    if (!scene || !zonesOf(scene)) return false;
    return (scene.age_ms || 0) <= staleMs;
  }

  function selectMarker(scene, target) {
    if (!scene) return null;
    let pool = scene.markers;
    if (!pool || !pool.length) pool = scene.marker ? [scene.marker] : [];
    pool = pool.filter(Boolean);
    if (!pool.length) return null;
    if (target !== null && target !== undefined) {
      for (const item of pool) {
        if (Number(item.id) === Number(target)) return item;
      }
      return null;
    }
    return pool.slice().sort((a, b) => Math.abs(a.cx - 0.5) - Math.abs(b.cx - 0.5))[0];
  }

  function markerSteer(marker, kTarget) {
    if (!marker) return null;
    return clamp(kTarget * (Number(marker.cx ?? 0.5) - 0.5) * 2, -1, 1);
  }

  function approachSpeed(marker, cfg, cap) {
    const maxV = Number(cfg.MAX_V);
    const slowV = Number(cfg.SLOW_FACTOR) * maxV;
    const arrive = Number(cfg.ARRIVE_CM);
    const slowCm = Number(cfg.SLOW_CM);
    let speed = maxV;
    if (marker && marker.dist_cm !== undefined && marker.dist_cm !== null) {
      const dist = Number(marker.dist_cm);
      if (dist <= arrive) speed = slowV;
      else {
        const span = Math.max(slowCm - arrive, 1);
        const mix = clamp((dist - arrive) / span, 0, 1);
        speed = slowV + (maxV - slowV) * mix;
      }
    }
    return Math.min(speed, cap);
  }

  const HOLD = new Set(["dwelling", "awaiting_confirm", "paused", "halted", "done", "cancelled", "failed", "idle_hold"]);
  const MOVING = new Set(["moving", "searching", "returning", "assigned"]);
  const KEEP_E = new Set(["R1_ESTOP", "R2_DIST_FAULT", "R2_DIST_STALE", "R3_DEADMAN", "R5_STOP_SPIN", "R_HOLD", "R9_SEARCH"]);

  function command(v, e, spin, mode, ttl, flag, reason, armed) {
    return { v, e, spin, mode, ttl_ms: ttl, safety_flag: flag, reason, armed };
  }

  function finish(cmd, ctx) {
    if (Math.abs(cmd.spin) < 1e-12 && !KEEP_E.has(cmd.reason)) ctx = Object.assign({}, ctx, { last_e: cmd.e });
    return [cmd, ctx];
  }

  function decide(inputs, ctxRaw) {
    let ctx = ctxFrom(ctxRaw);
    const cfg = mergedCfg(inputs.cfg);
    const sensor = inputs.sensor || {};
    const scene = inputs.scene;
    const modeIn = inputs.mode || {};
    const mission = inputs.mission || {};
    const now = inputs.now_ms || 0;
    const mode = modeIn.mode || "manual";
    const armed = modeIn.armed === undefined ? true : !!modeIn.armed;
    const ttl = Number(cfg.CMD_TTL_MS);
    const maxV = Number(cfg.MAX_V);
    const maxSpin = Number(cfg.MAX_SPIN);
    const slowV = Number(cfg.SLOW_FACTOR) * maxV;
    const stopCm = Number(cfg.STOP_CM);
    const slowCm = Number(cfg.SLOW_CM);

    if (mode === "estop" || !armed) return finish(command(0, 0, 0, "estop", ttl, "estop", "R1_ESTOP", false), ctx);

    const dStatus = sensor.d_status || "fault";
    const age = sensor.age_ms === undefined || sensor.age_ms === null ? 1e9 : Number(sensor.age_ms);
    const distance = sensor.d === undefined || sensor.d === null ? null : Number(sensor.d);
    if (dStatus === "fault" || age > Number(cfg.DIST_STALE_MS)) {
      const fault = dStatus === "fault";
      return finish(command(0, 0, 0, mode, ttl, fault ? "dist_fault" : "dist_stale", fault ? "R2_DIST_FAULT" : "R2_DIST_STALE", true), ctx);
    }
    if (mode === "manual") {
      const manualAge = modeIn.manual_age_ms === undefined || modeIn.manual_age_ms === null ? 1e9 : Number(modeIn.manual_age_ms);
      if (manualAge > Number(cfg.MANUAL_TTL_MS)) return finish(command(0, 0, 0, "manual", ttl, "manual_timeout", "R3_DEADMAN", true), ctx);
      return finish(command(clamp(Number(modeIn.manual_v || 0), -maxV, maxV), 0, clamp(Number(modeIn.manual_spin || 0), -maxSpin, maxSpin), "manual", ttl, "", "R3_MANUAL", true), ctx);
    }

    const fresh = sceneFresh(scene, Number(cfg.SCENE_STALE_MS));
    const zones = fresh ? zonesOf(scene) : null;
    const close = dStatus === "ok" && distance !== null && distance <= stopCm;
    if (close) {
      let spin = 0;
      if (zones) {
        const side = zones[0] <= zones[2] ? "L" : "R";
        spin = clamp(side === "L" ? Number(cfg.AVOID_SPIN) : -Number(cfg.AVOID_SPIN), -maxSpin, maxSpin);
      }
      return finish(command(0, 0, spin, mode, ttl, "stop_zone", "R5_STOP_SPIN", true), ctx);
    }
    const quality = scene && typeof scene === "object" ? !!scene.quality_flag : false;
    if (!fresh || quality) {
      const reason = quality && fresh ? "R4_QUALITY" : "R4_SCENE_STALE";
      return finish(command(slowV, clamp(ctx.last_e, -1, 1), 0, mode, ttl, reason === "R4_QUALITY" ? "quality" : "scene_stale", reason, true), ctx);
    }

    let next = ctx;
    const zoneL = zones[0];
    const zoneC = zones[1];
    const zoneR = zones[2];
    if (next.avoid_latched) {
      if (zoneC < Number(cfg.CENTER_CLEAR)) {
        if (next.clear_since_ms < 0) next = Object.assign({}, next, { clear_since_ms: now });
      } else if (next.clear_since_ms >= 0) next = Object.assign({}, next, { clear_since_ms: -1 });
    }
    const holdMs = Number(cfg.AVOID_HOLD_MS);
    if (next.avoid_latched) {
      const clearFor = next.clear_since_ms >= 0 ? now - next.clear_since_ms : -1;
      if (now >= next.avoid_hold_until_ms && clearFor >= holdMs) {
        next = Object.assign({}, next, { avoid_latched: false, avoid_side: "", clear_since_ms: -1, avoid_hold_until_ms: 0 });
      }
    }
    if (!next.avoid_latched && zoneC >= Number(cfg.ZONE_BLOCKED)) {
      next = Object.assign({}, next, {
        avoid_latched: true,
        avoid_side: zoneL <= zoneR ? "L" : "R",
        avoid_hold_until_ms: now + holdMs,
        clear_since_ms: -1,
      });
    }
    if (next.avoid_latched) {
      const side = next.avoid_side || (zoneL <= zoneR ? "L" : "R");
      const steer = clamp(side === "L" ? -Number(cfg.AVOID_STEER) : Number(cfg.AVOID_STEER), -1, 1);
      return finish(command(slowV, steer, 0, mode, ttl, "avoid", "R6_AVOID", true), next);
    }

    const active = !!mission.active;
    const phase = mission.phase || "idle";
    const target = active ? mission.target_marker : null;
    const trackMarker = active ? selectMarker(scene, target) : null;
    const cruiseMarker = selectMarker(scene, null);
    if (active && HOLD.has(phase)) return finish(command(0, 0, 0, mode, ttl, "hold", "R_HOLD", true), next);

    let speedCap = maxV;
    let capped = false;
    const near = dStatus === "ok" && distance !== null && distance <= slowCm;
    if (dStatus === "far" || near) {
      speedCap = slowV;
      capped = true;
    }
    if (active && MOVING.has(phase)) {
      if (trackMarker) {
        const steer = markerSteer(trackMarker, Number(cfg.K_TARGET)) || 0;
        return finish(command(approachSpeed(trackMarker, cfg, speedCap), steer, 0, mode, ttl, capped ? "slow" : "", capped ? "R7_SLOW" : "R8_TRACK", true), next);
      }
      return finish(command(0, 0, clamp(Number(cfg.SEARCH_SPIN), -maxSpin, maxSpin), mode, ttl, "", "R9_SEARCH", true), next);
    }
    const steer = markerSteer(cruiseMarker, Number(cfg.K_TARGET)) || 0;
    return finish(command(speedCap, steer, 0, mode, ttl, capped ? "slow" : "", capped ? "R7_SLOW" : "R9_CRUISE", true), next);
  }

  function zoneScore(edge, yolo, edgeW) {
    return clamp(Math.max(Number(edge), Number(edgeW) * Number(yolo)), 0, 1);
  }

  function wheelSpeeds(v, e, spin, cfg) {
    cfg = mergedCfg(cfg);
    const maxV = Number(cfg.MAX_V);
    const half = Number(cfg.WHEEL_BASE_M) / 2;
    let left;
    let right;
    if (Math.abs(spin) > 1e-9) {
      left = -spin * half;
      right = spin * half;
    } else {
      left = v * (1 + Number(cfg.K_STEER) * e);
      right = v * (1 - Number(cfg.K_STEER) * e);
    }
    return [clamp(left, -maxV, maxV), clamp(right, -maxV, maxV)];
  }

  function wrapAngle(theta) {
    const tau = Math.PI * 2;
    theta = theta % tau;
    if (theta > Math.PI) theta -= tau;
    else if (theta <= -Math.PI) theta += tau;
    return theta;
  }

  function integratePose(pose, v, e, spin, dt, cfg) {
    const wheels = wheelSpeeds(v, e, spin, cfg);
    const base = Number(mergedCfg(cfg).WHEEL_BASE_M);
    const linear = (wheels[0] + wheels[1]) / 2;
    const omega = base ? (wheels[1] - wheels[0]) / base : 0;
    const mid = pose.theta + (omega * dt) / 2;
    return {
      x: pose.x + linear * Math.cos(mid) * dt,
      y: pose.y + linear * Math.sin(mid) * dt,
      theta: wrapAngle(pose.theta + omega * dt),
    };
  }

  function integrateCm(poseCm, v, e, spin, dt, cfg) {
    const pose = integratePose({ x: poseCm.x / 100, y: poseCm.y / 100, theta: poseCm.theta }, v, e, spin, dt, cfg);
    return { x: pose.x * 100, y: pose.y * 100, theta: pose.theta };
  }

  function integrateWheelsCm(poseCm, left, right, dt, cfg) {
    const base = Number(mergedCfg(cfg).WHEEL_BASE_M);
    const linear = (left + right) / 2;
    const omega = base ? (right - left) / base : 0;
    const mid = poseCm.theta + (omega * dt) / 2;
    return {
      x: poseCm.x + linear * 100 * Math.cos(mid) * dt,
      y: poseCm.y + linear * 100 * Math.sin(mid) * dt,
      theta: wrapAngle(poseCm.theta + omega * dt),
    };
  }

  function clone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function enterStep(mission, now, cfg) {
    const steps = mission.steps;
    if (mission.index >= steps.length) {
      if (mission.loop && steps.length) mission.index = 0;
      else {
        Object.assign(mission, { phase: "done", active: false, target_marker: null, result: "done", dwell_left_ms: 0, search_left_ms: 0, arrive_count: 0, updated_ms: now });
        return mission;
      }
    }
    const step = steps[mission.index];
    mission.arrive_count = 0;
    mission.target_marker = step.marker_id;
    mission.search_left_ms = 0;
    if (step.kind === "go") {
      mission.phase = Number(step.marker_id) === Number(cfg.HOME_MARKER_ID) ? "returning" : "moving";
      mission.dwell_left_ms = 0;
    } else if (step.kind === "wait_confirm") {
      mission.phase = "awaiting_confirm";
      mission.dwell_left_ms = 0;
    } else if (step.kind === "wait_dwell") {
      mission.phase = "dwelling";
      mission.dwell_left_ms = step.dwell_ms || Number(cfg.MISSION_DWELL_MS);
    } else {
      mission.phase = "moving";
      mission.dwell_left_ms = 0;
    }
    mission.updated_ms = now;
    return mission;
  }

  function makeMission(type, markers, now, dwellMs, homeId, missionId, cfg, loopFlag) {
    cfg = mergedCfg(cfg);
    const dwell = dwellMs === undefined || dwellMs === null ? Number(cfg.MISSION_DWELL_MS) : Number(dwellMs);
    const home = homeId === undefined || homeId === null ? Number(cfg.HOME_MARKER_ID) : Number(homeId);
    const kind = String(type || "").toLowerCase();
    let steps = [];
    let loop = false;
    if (kind === "transport") {
      steps = [
        { kind: "go", marker_id: Number(markers[0]) },
        { kind: "wait_confirm", marker_id: Number(markers[0]) },
        { kind: "go", marker_id: Number(markers[1]) },
        { kind: "wait_dwell", marker_id: Number(markers[1]), dwell_ms: dwell },
        { kind: "go", marker_id: home },
      ];
    } else if (kind === "delivery") {
      steps = [
        { kind: "go", marker_id: Number(markers[0]) },
        { kind: "wait_dwell", marker_id: Number(markers[0]), dwell_ms: dwell },
        { kind: "go", marker_id: home },
      ];
    } else if (kind === "goto") {
      steps = markers.map((marker) => ({ kind: "go", marker_id: Number(marker) }));
      loop = !!loopFlag;
    } else if (kind === "patrol") {
      steps = markers.map((marker) => ({ kind: "go", marker_id: Number(marker) }));
      loop = true;
    }
    const mission = {
      id: missionId || "",
      type: kind,
      steps,
      index: 0,
      phase: "assigned",
      target_marker: null,
      dwell_left_ms: 0,
      search_left_ms: 0,
      arrive_count: 0,
      active: true,
      loop,
      paused_from: "",
      result: "",
      updated_ms: now,
    };
    return enterStep(mission, now, cfg);
  }

  function advance(mission, snap, dtMs, now, cfg) {
    cfg = mergedCfg(cfg);
    mission = clone(mission);
    snap = snap || {};
    const events = [];
    if (!mission.active) return [mission, events];
    if (snap.estop) {
      Object.assign(mission, { phase: "halted", active: false, result: "halted", updated_ms: now });
      events.push("halted");
      return [mission, events];
    }
    if (mission.phase === "paused") return [mission, events];
    if (mission.phase === "dwelling") {
      mission.dwell_left_ms -= dtMs;
      if (mission.dwell_left_ms <= 0) {
        events.push("dwell_done");
        mission.index += 1;
        enterStep(mission, now, cfg);
        events.push("phase:" + mission.phase);
      }
      mission.updated_ms = now;
      return [mission, events];
    }
    if (mission.phase === "awaiting_confirm") {
      if (snap.confirm) {
        events.push("confirmed");
        mission.index += 1;
        enterStep(mission, now, cfg);
        events.push("phase:" + mission.phase);
      }
      mission.updated_ms = now;
      return [mission, events];
    }
    if (["moving", "searching", "returning", "assigned"].includes(mission.phase)) {
      const marker = snap.marker;
      const target = mission.target_marker;
      const visible = !!(marker && target !== null && target !== undefined && Number(marker.id) === Number(target));
      if (visible) {
        const centered = Math.abs(Number(marker.cx ?? 0.5) - 0.5) <= Number(cfg.MARKER_CENTER_TOL);
        const close = marker.dist_cm !== undefined && marker.dist_cm !== null && Number(marker.dist_cm) <= Number(cfg.ARRIVE_CM);
        mission.arrive_count = centered && close ? Number(mission.arrive_count) + 1 : 0;
      } else mission.arrive_count = 0;
      if (Number(mission.arrive_count) >= Number(cfg.ARRIVE_HOLD_FRAMES)) {
        events.push("arrived");
        mission.index += 1;
        enterStep(mission, now, cfg);
        events.push("phase:" + mission.phase);
        mission.updated_ms = now;
        return [mission, events];
      }
      if (!visible) {
        if (mission.phase !== "searching") {
          mission.phase = "searching";
          mission.search_left_ms = Number(cfg.SEARCH_TIMEOUT_MS);
          events.push("searching");
        } else {
          mission.search_left_ms -= dtMs;
          if (mission.search_left_ms <= 0) {
            Object.assign(mission, { phase: "failed", active: false, result: "search_timeout" });
            events.push("failed");
          }
        }
      } else if (mission.phase === "searching") {
        mission.phase = Number(target) === Number(cfg.HOME_MARKER_ID) ? "returning" : "moving";
        events.push(mission.phase);
      }
      mission.updated_ms = now;
      return [mission, events];
    }
    mission.updated_ms = now;
    return [mission, events];
  }

  root.RobotLogic = {
    decide,
    selectMarker,
    zoneScore,
    wheelSpeeds,
    integratePose,
    integrateCm,
    integrateWheelsCm,
    makeMission,
    advance,
    wrapAngle,
    mergedCfg,
  };
})(typeof globalThis !== "undefined" ? globalThis : this);
