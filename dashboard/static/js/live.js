(function () {
  "use strict";
  const client = globalThis.RobotClient;
  const frame = document.getElementById("frame");
  const frameAge = document.getElementById("frame-age");
  const frameEmpty = document.getElementById("frame-empty");
  const chips = document.getElementById("chips");
  const map = document.getElementById("map");
  const authority = document.getElementById("authority");
  const why = document.getElementById("why");
  const link = document.getElementById("link");
  const mission = document.getElementById("mission");
  const events = document.getElementById("events");
  const lease = document.getElementById("lease");
  const filter = document.createElement("select");
  filter.className = "mb-2 rounded bg-slate-950 px-2 py-1 text-xs";
  ["all", "info", "warning", "error"].forEach((name) => {
    const option = document.createElement("option");
    option.value = name;
    option.textContent = name;
    filter.appendChild(option);
  });
  events.parentElement.insertBefore(filter, events);

  let latest = null;
  let socketOpen = false;
  let lastFrameUrl = "";
  let held = null;
  let rearmTimer = null;
  const latencyX = [];
  const latencyY = [];
  let chart = null;
  let you = "";
  let holding = false;

  function chip(text, tone) {
    const colors = {
      ok: "bg-emerald-500/20 text-emerald-200",
      warn: "bg-amber-500/20 text-amber-200",
      bad: "bg-red-500/20 text-red-200",
    };
    return '<span class="rounded px-2 py-1 ' + colors[tone] + '">' + text + "</span>";
  }

  function ageTone(age, online) {
    if (!online) return "bad";
    if (age > 800) return "warn";
    return "ok";
  }

  function device(data, role) {
    return (data.devices || []).find((item) => item.role === role) || null;
  }

  function niceStep(span) {
    const raw = span / 5;
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const norm = raw / mag;
    return (norm < 1.5 ? 1 : norm < 3.5 ? 2 : norm < 7.5 ? 5 : 10) * mag;
  }

  function drawMap(data) {
    const ratio = window.devicePixelRatio || 1;
    const cssW = map.clientWidth || 360;
    const cssH = Math.round(cssW * 0.78);
    if (map.width !== Math.round(cssW * ratio) || map.height !== Math.round(cssH * ratio)) {
      map.width = Math.round(cssW * ratio);
      map.height = Math.round(cssH * ratio);
      map.style.height = cssH + "px";
    }
    const ctx = map.getContext("2d");
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    const w = cssW;
    const h = cssH;
    ctx.fillStyle = "#020617";
    ctx.fillRect(0, 0, w, h);
    const trail = data.trail || [];
    const pose = data.pose || { x: 0, y: 0, theta: 0 };
    const pts = trail.concat([pose, { x: 0, y: 0 }]);
    let minX = Infinity;
    let maxX = -Infinity;
    let minY = Infinity;
    let maxY = -Infinity;
    pts.forEach((p) => {
      minX = Math.min(minX, p.x);
      maxX = Math.max(maxX, p.x);
      minY = Math.min(minY, p.y);
      maxY = Math.max(maxY, p.y);
    });
    const pad = 28;
    const span = Math.max(maxX - minX, maxY - minY, 1, 0.5) * 1.2;
    const cx = (minX + maxX) / 2;
    const cy = (minY + maxY) / 2;
    const scale = (Math.min(w, h) - pad * 2) / span;
    const toX = (x) => w / 2 + (x - cx) * scale;
    const toY = (y) => h / 2 - (y - cy) * scale;
    const step = niceStep(span);
    ctx.lineWidth = 1;
    ctx.strokeStyle = "#1e293b";
    ctx.fillStyle = "#64748b";
    ctx.font = "10px sans-serif";
    const x0 = Math.floor((cx - span / 2) / step) * step;
    const y0 = Math.floor((cy - span / 2) / step) * step;
    for (let gx = x0; gx <= cx + span / 2; gx += step) {
      ctx.beginPath();
      ctx.moveTo(toX(gx), 0);
      ctx.lineTo(toX(gx), h);
      ctx.stroke();
    }
    for (let gy = y0; gy <= cy + span / 2; gy += step) {
      ctx.beginPath();
      ctx.moveTo(0, toY(gy));
      ctx.lineTo(w, toY(gy));
      ctx.stroke();
    }
    ctx.fillStyle = "#64748b";
    ctx.fillText(step + " m grid", 8, h - 8);
    ctx.strokeStyle = "#22d3ee";
    ctx.lineWidth = 2;
    ctx.beginPath();
    trail.forEach((p, i) => {
      if (i === 0) ctx.moveTo(toX(p.x), toY(p.y));
      else ctx.lineTo(toX(p.x), toY(p.y));
    });
    ctx.stroke();
    ctx.fillStyle = "#34d399";
    ctx.beginPath();
    ctx.arc(toX(0), toY(0), 5, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#94a3b8";
    ctx.fillText("home (start)", toX(0) + 8, toY(0) - 6);
    ctx.save();
    ctx.translate(toX(pose.x), toY(pose.y));
    ctx.rotate(-pose.theta);
    ctx.fillStyle = "#f8fafc";
    ctx.beginPath();
    ctx.moveTo(12, 0);
    ctx.lineTo(-8, 6);
    ctx.lineTo(-8, -6);
    ctx.closePath();
    ctx.fill();
    ctx.restore();
    ctx.fillStyle = "#fbbf24";
    ctx.font = "11px sans-serif";
    ctx.fillText("estimated from wheel commands", 8, 14);
    if (!trail.length) {
      ctx.fillStyle = "#94a3b8";
      ctx.textAlign = "center";
      ctx.fillText("No motion yet", w / 2, h / 2 + 30);
      ctx.textAlign = "left";
    }
  }

  function render(data) {
    latest = data;
    const motor = device(data, "motor");
    const cam = device(data, "cam");
    const motorAge = motor ? motor.age_ms : null;
    const camAge = cam ? cam.age_ms : null;
    chips.innerHTML = [
      chip("server " + (socketOpen ? "live" : "polling"), socketOpen ? "ok" : "warn"),
      chip("motor " + (motor && motor.online ? motorAge + " ms" : "offline"), ageTone(motorAge || 9999, !!(motor && motor.online))),
      chip("cam " + (cam && cam.online ? camAge + " ms" : "offline"), ageTone(camAge || 9999, !!(cam && cam.online))),
      chip(data.vision_degraded ? "vision degraded" : "vision", data.vision_degraded ? "warn" : "ok"),
    ].join("");
    const latched = data.armed === false || data.mode === "estop";
    if (latched) authority.textContent = "Authority: firmware safety latch. Motion stays stopped until re-arm.";
    else if (data.mode === "manual") authority.textContent = "Authority: operator manual. The deadman stops the robot if this pad goes quiet.";
    else authority.textContent = "Authority: server decision. Firmware still enforces stop distance, TTL and the e-stop latch.";
    const reason = data.why || {};
    const ctx = reason.ctx || {};
    why.innerHTML = [
      "rule " + (reason.reason || "—"),
      "flag " + (reason.safety_flag || "—"),
      "avoid " + (ctx.avoid_latched ? ctx.avoid_side + " until " + ctx.avoid_hold_until_ms : "clear"),
      "sensor " + JSON.stringify(reason.sensor || {}),
      "zones " + JSON.stringify(reason.zones || {}),
    ].map((line) => "<div>" + line + "</div>").join("");
    const stats = data.link || {};
    link.innerHTML = [
      ["sensor fps", stats.sensor_fps],
      ["sensor loss", stats.sensor_loss],
      ["frame fps", stats.frame_fps],
      ["latency p50", stats.latency_p50],
      ["latency p95", stats.latency_p95],
      ["command age", stats.command_age_ms],
      ["clock offset", stats.offset_ms],
      ["jitter", stats.jitter_ms],
    ].map((pair) => "<div class='rounded bg-slate-950 px-2 py-1'><div class='text-xs text-slate-500'>" + pair[0] + "</div><div>" + (pair[1] ?? "—") + "</div></div>").join("");
    const job = data.mission || {};
    mission.textContent = (job.active ? "active" : "idle") + " · " + (job.type || "none") + " · " + (job.phase || "idle")
      + " · marker " + (job.target_marker ?? "—") + " · dwell " + (job.dwell_left_ms || 0) + " ms";
    const wanted = filter.value;
    events.innerHTML = "";
    (data.events || []).filter((item) => wanted === "all" || item.level === wanted).forEach((item) => {
      const li = document.createElement("li");
      li.textContent = (item.level || "info") + " " + (item.type || "") + " " + JSON.stringify(item.payload || item);
      events.appendChild(li);
    });
    const holder = (data.lease && data.lease.holder) || "nobody";
    lease.textContent = "control: " + ((data.lease && data.lease.id) || "—") + " (" + holder + ")" + (you && data.lease && data.lease.id === you ? " · you" : "");
    drawMap(data);
    if (globalThis.uPlot && stats.latency_p95 != null) {
      latencyX.push(latencyX.length);
      latencyY.push(Number(stats.latency_p95) || 0);
      if (latencyX.length > 60) {
        latencyX.shift();
        latencyY.shift();
        latencyX.forEach((_, i) => { latencyX[i] = i; });
      }
      if (!chart) {
        chart = new uPlot({
          width: document.getElementById("latency-chart").clientWidth || 280,
          height: 120,
          series: [{}, { stroke: "#22d3ee", label: "p95 ms" }],
          axes: [{ show: false }, { stroke: "#94a3b8" }],
          legend: { show: false },
        }, [latencyX.slice(), latencyY.slice()], document.getElementById("latency-chart"));
      } else {
        chart.setData([latencyX.slice(), latencyY.slice()]);
      }
    }
  }

  function showFrame(url, age, seq) {
    if (lastFrameUrl) URL.revokeObjectURL(lastFrameUrl);
    lastFrameUrl = url.startsWith("blob:") ? url : "";
    frame.src = url;
    frame.classList.remove("hidden");
    frameEmpty.classList.add("hidden");
    frameAge.classList.remove("hidden");
    frameAge.textContent = "seq " + seq + " · " + age + " ms";
  }

  async function refresh() {
    try {
      const data = await client.api("GET", "/api/v1/state");
      render(data);
    } catch (err) {
      client.toast(err.message || "state unavailable", "error");
    }
  }

  async function pollFrame() {
    try {
      const response = await fetch("/api/v1/frame.jpg?t=" + Date.now(), { credentials: "same-origin" });
      if (!response.ok) return;
      const blob = await response.blob();
      showFrame(URL.createObjectURL(blob), "polled", "—");
    } catch (err) {
      frame.classList.add("hidden");
      frameEmpty.classList.remove("hidden");
      frameAge.classList.add("hidden");
    }
  }

  document.querySelectorAll(".mode").forEach((button) => {
    button.addEventListener("click", async () => {
      try {
        await client.api("POST", "/api/v1/mode", { mode: button.dataset.mode });
      } catch (err) {
        client.toast(err.message, "error");
      }
    });
  });

  document.getElementById("take").addEventListener("click", async () => {
    try {
      const data = await client.api("POST", "/api/v1/control/acquire", {});
      you = data.holder;
      holding = true;
      client.toast("You have the control lease");
    } catch (err) {
      client.toast(err.message, "error");
    }
  });

  function sendManual(v, spin) {
    client.api("POST", "/api/v1/manual", { v, spin }).catch((err) => {
      if (!sendManual.told) client.toast(err.message, "error");
      sendManual.told = true;
    });
  }

  document.querySelectorAll(".pad").forEach((button) => {
    const start = (event) => {
      event.preventDefault();
      held = button;
      sendManual(Number(button.dataset.v), Number(button.dataset.spin));
    };
    const stop = () => {
      if (held !== button) return;
      held = null;
      sendManual(0, 0);
    };
    button.addEventListener("pointerdown", start);
    button.addEventListener("pointerup", stop);
    button.addEventListener("pointerleave", stop);
  });

  const keys = { w: [0.2, 0], s: [-0.2, 0], a: [0, 0.6], d: [0, -0.6] };
  document.addEventListener("keydown", (event) => {
    if (document.body.dataset.page !== "live") return;
    const typing = event.target && /INPUT|TEXTAREA|SELECT/.test(event.target.tagName);
    if (typing) return;
    const move = keys[event.key.toLowerCase()];
    if (!move || event.repeat) return;
    sendManual(move[0], move[1]);
  });
  document.addEventListener("keyup", (event) => {
    if (keys[event.key.toLowerCase()]) sendManual(0, 0);
  });

  setInterval(() => {
    if (held) sendManual(Number(held.dataset.v), Number(held.dataset.spin));
    const pads = navigator.getGamepads ? navigator.getGamepads() : [];
    const pad = pads && pads[0];
    if (holding && pad && !held) {
      const y = -(pad.axes[1] || 0);
      const x = pad.axes[0] || 0;
      if (Math.hypot(x, y) > 0.2) sendManual(Math.max(-0.3, Math.min(0.3, y * 0.3)), Math.max(-0.8, Math.min(0.8, -x)));
    }
    if (holding) client.api("POST", "/api/v1/control/heartbeat", {}).catch(() => {});
  }, 200);

  const rearm = document.getElementById("rearm");
  rearm.addEventListener("pointerdown", () => {
    rearmTimer = setTimeout(async () => {
      try {
        await client.api("POST", "/api/v1/rearm", { confirm: true });
        client.toast("Re-armed into manual. The latch is clear.");
      } catch (err) {
        client.toast(err.message, "error");
      }
    }, 1000);
  });
  const cancelRearm = () => clearTimeout(rearmTimer);
  rearm.addEventListener("pointerup", cancelRearm);
  rearm.addEventListener("pointerleave", cancelRearm);
  filter.addEventListener("change", () => { if (latest) render(latest); });

  client.connect({
    onopen() { socketOpen = true; },
    onclose() { socketOpen = false; },
    onjson(message) {
      if (message.type === "hello") you = message.you || you;
      if (message.data) render(message.data);
      if (message.type === "telemetry" && message.data) render(message.data);
    },
    onframe(packet) { showFrame(packet.url, packet.age, packet.seq); },
  });
  setInterval(() => { if (!socketOpen) refresh(); }, 500);
  setInterval(pollFrame, 1000);
  refresh();
})();
