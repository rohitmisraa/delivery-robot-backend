/* Drive page: hold-to-drive buttons + W/A/S/D, live camera, robot status.
 *
 * The server forgets manual input after MANUAL_TTL_MS (400 ms; 1 s on the VPS) and the robot stops when its
 * command is older than ttl_ms, so while a control is held this page re-sends it every
 * 100 ms. Releasing (or losing focus, or closing the tab) stops the robot. */
(function () {
  "use strict";
  const client = window.RobotClient;
  const cfg = window.SHARED_CONFIG || {};
  const MAX_V = Number(cfg.MAX_V || 0.4);        // m/s
  const MAX_SPIN = Number(cfg.MAX_SPIN || 1.2);  // rad/s, + = counter-clockwise (left)
  const SEND_MS = 100;

  const $ = (id) => document.getElementById(id);
  const video = $("drive-video");
  const noVideo = $("drive-novideo");
  const banner = $("drive-banner");
  const log = $("drive-log");
  const speed = $("drive-speed");
  const turn = $("drive-turn");

  const held = new Set();   // "forward" | "backward" | "left" | "right"
  let wasDriving = false;
  let stopBursts = 0;
  let latched = false;

  function say(text) { log.textContent = text; }
  function showBanner(text) {
    banner.textContent = text || "";
    banner.classList.toggle("hidden", !text);
  }

  /* ---------- drive loop ---------- */
  function currentCommand() {
    const v = MAX_V * Number(speed.value) / 100;
    const spin = MAX_SPIN * Number(turn.value) / 100;
    // Turning pivots in place (the robot treats spin != 0 as a pivot), so it wins over forward/back.
    if (held.has("left") && !held.has("right")) return { v: 0, spin: spin };
    if (held.has("right") && !held.has("left")) return { v: 0, spin: -spin };
    if (held.has("forward") && !held.has("backward")) return { v: v, spin: 0 };
    if (held.has("backward") && !held.has("forward")) return { v: -v, spin: 0 };
    return { v: 0, spin: 0 };
  }

  let inFlight = false;
  async function send(cmd) {
    if (inFlight) return;  // never queue up stale commands behind a slow request
    inFlight = true;
    try {
      await client.api("POST", "/api/v1/manual", cmd);
      if (latched) { latched = false; showBanner(""); }
    } catch (err) {
      if (err.code === "ESTOP_LATCHED") {
        latched = true;
        showBanner("E-STOP is latched. Press Re-arm when the area is clear.");
      } else if (err.code === "LEASE_HELD") {
        showBanner(err.message + ". Press Take control.");
      } else if (err.status === 401) {
        showBanner("Signed out. Reload the page and sign in.");
      } else {
        say("Send failed: " + err.message);
      }
    } finally {
      inFlight = false;
    }
  }

  setInterval(() => {
    const cmd = currentCommand();
    const driving = cmd.v !== 0 || cmd.spin !== 0;
    if (driving) {
      send(cmd);
      stopBursts = 3;
    } else if (wasDriving || stopBursts > 0) {
      send({ v: 0, spin: 0 });  // a few explicit stops after release
      stopBursts = Math.max(0, stopBursts - 1);
    }
    wasDriving = driving;
    document.querySelectorAll(".drive-btn").forEach((b) => {
      b.classList.toggle("bg-cyan-600", held.has(b.dataset.dir));
      b.classList.toggle("bg-slate-800", !held.has(b.dataset.dir));
    });
  }, SEND_MS);

  // Keep the control lease alive while the page is open, even when idle.
  setInterval(() => { client.api("POST", "/api/v1/control/heartbeat", {}).catch(() => {}); }, 1000);

  function stopAll() {
    held.clear();
    stopBursts = 3;
    send({ v: 0, spin: 0 });
  }

  /* ---------- keyboard ---------- */
  const KEYS = {
    KeyW: "forward", ArrowUp: "forward",
    KeyS: "backward", ArrowDown: "backward",
    KeyA: "left", ArrowLeft: "left",
    KeyD: "right", ArrowRight: "right",
  };
  window.addEventListener("keydown", (e) => {
    if (e.target && (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA") && e.target.type !== "range") return;
    if (e.code === "Space") { e.preventDefault(); stopAll(); return; }
    const dir = KEYS[e.code];
    if (!dir) return;
    e.preventDefault();
    held.add(dir);
  });
  window.addEventListener("keyup", (e) => {
    const dir = KEYS[e.code];
    if (dir) held.delete(dir);
  });
  window.addEventListener("blur", stopAll);
  document.addEventListener("visibilitychange", () => { if (document.hidden) stopAll(); });
  window.addEventListener("pagehide", stopAll);

  /* ---------- on-screen buttons (mouse + touch) ---------- */
  document.querySelectorAll(".drive-btn").forEach((button) => {
    const dir = button.dataset.dir;
    const press = (e) => { e.preventDefault(); button.setPointerCapture && button.setPointerCapture(e.pointerId); held.add(dir); };
    const release = () => held.delete(dir);
    button.addEventListener("pointerdown", press);
    button.addEventListener("pointerup", release);
    button.addEventListener("pointercancel", release);
    button.addEventListener("lostpointercapture", release);
    button.addEventListener("contextmenu", (e) => e.preventDefault());
  });
  $("drive-stop").addEventListener("click", stopAll);

  speed.addEventListener("input", () => { $("drive-speed-val").textContent = speed.value + "%"; });
  turn.addEventListener("input", () => { $("drive-turn-val").textContent = turn.value + "%"; });

  $("drive-take").addEventListener("click", async () => {
    try {
      await client.api("POST", "/api/v1/control/acquire", {});
      showBanner("");
      say("You have control.");
    } catch (err) { say("Take control failed: " + err.message); }
  });
  $("drive-rearm").addEventListener("click", async () => {
    try {
      await client.api("POST", "/api/v1/rearm", { confirm: true });
      latched = false;
      showBanner("");
      say("Re-armed. You can drive.");
    } catch (err) { say("Re-arm failed: " + err.message); }
  });

  /* ---------- video: fetch the newest frame back to back ---------- */
  let frames = 0;
  let lastUrl = null;
  let lastSeq = "";
  async function videoLoop() {
    for (;;) {
      const started = performance.now();
      try {
        const response = await fetch("/api/v1/frame.jpg?after=" + lastSeq + "&t=" + Date.now(), { credentials: "same-origin", cache: "no-store" });
        if (response.status === 204) {
          // no newer frame yet
        } else if (response.ok) {
          lastSeq = response.headers.get("X-Frame-Seq") || "";
          const blob = await response.blob();
          const url = URL.createObjectURL(blob);
          video.src = url;
          if (lastUrl) URL.revokeObjectURL(lastUrl);
          lastUrl = url;
          noVideo.classList.add("hidden");
          frames++;
        } else {
          noVideo.classList.remove("hidden");
          noVideo.textContent = response.status === 404 ? "Waiting for camera…" : "Video error " + response.status;
        }
      } catch (err) {
        noVideo.classList.remove("hidden");
        noVideo.textContent = "Video connection lost, retrying…";
      }
      const wait = 120 - (performance.now() - started);
      await new Promise((r) => setTimeout(r, Math.max(30, wait)));
    }
  }
  videoLoop();

  /* ---------- status ---------- */
  async function statusLoop() {
    for (;;) {
      try {
        const data = await client.api("GET", "/api/v1/state");
        const devices = data.devices || [];
        const motor = devices.find((d) => d.role === "motor");
        const cam = devices.find((d) => d.role === "cam");
        $("drive-robot").textContent = motor && motor.online ? "online" : "OFFLINE";
        $("drive-cam").textContent = data.link && data.link.frame_fps
          ? data.link.frame_fps.toFixed(1) + " fps from robot"
          : (cam ? "no frames" : "not seen");
        const s = data.sensor;
        $("drive-dist").textContent = !s ? "distance —"
          : s.d == null ? "distance: nothing in range" : "distance: " + Number(s.d).toFixed(0) + " cm";
        const c = data.command;
        $("drive-cmd").textContent = c ? (c.v !== 0 || c.spin !== 0 ? "moving" : "stopped") + " · " + (c.reason || "") : "—";
        const lease = data.lease || {};
        $("drive-lease").textContent = !lease.id ? "free" : (lease.id === data.you ? "you" : lease.holder);
        if (data.armed === false) {
          latched = true;
          showBanner("E-STOP is latched. Press Re-arm when the area is clear.");
        } else if (motor && !motor.online) {
          showBanner("Robot is offline: check its power and Wi-Fi.");
        } else if (!latched) {
          showBanner("");
        }
      } catch (err) {
        if (err.status === 401) showBanner("Signed out. Reload the page and sign in.");
      }
      await new Promise((r) => setTimeout(r, 500));
    }
  }
  statusLoop();

  setInterval(() => {
    $("drive-fps").textContent = "video " + frames + " fps";
    frames = 0;
  }, 1000);

  client.api("POST", "/api/v1/control/acquire", {}).then(() => say("You have control. Hold W/A/S/D or the buttons.")).catch((err) => say(err.message));
})();
