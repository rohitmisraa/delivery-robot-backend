/* Shared REST and WebSocket client for every dashboard page. */
(function (root) {
  "use strict";

  const clock = {
    offset: 0,
    observe(serverMs) {
      if (!serverMs) return;
      const sample = Number(serverMs) - Date.now();
      this.offset = 0.9 * this.offset + 0.1 * sample;
    },
    now() {
      return Date.now() + this.offset;
    },
  };

  function csrf() {
    const match = document.cookie.match(/(?:^|; )csrf_token=([^;]*)/);
    return match ? decodeURIComponent(match[1]) : "";
  }

  function toast(text, kind) {
    const host = document.getElementById("toasts");
    const region = document.getElementById("live-region");
    if (region) region.textContent = text;
    if (!host) return;
    const item = document.createElement("div");
    const tone = kind === "error" ? "border-red-500 text-red-100" : "border-cyan-500 text-cyan-50";
    item.className = "pointer-events-auto rounded-lg border bg-slate-900/95 px-3 py-2 text-sm shadow " + tone;
    item.textContent = text;
    host.appendChild(item);
    setTimeout(() => item.remove(), 4000);
  }

  async function api(method, path, body) {
    const headers = { Accept: "application/json" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const token = csrf();
    if (token && method !== "GET") headers["X-CSRF-Token"] = token;
    const response = await fetch(path, {
      method,
      headers,
      credentials: "same-origin",
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    clock.observe(Number(response.headers.get("X-Server-Time") || 0));
    const type = response.headers.get("content-type") || "";
    const payload = type.includes("json") ? await response.json() : null;
    if (!response.ok || (payload && payload.ok === false)) {
      const error = new Error((payload && payload.error && payload.error.message) || response.statusText);
      error.status = response.status;
      error.code = payload && payload.error ? payload.error.code : "";
      throw error;
    }
    return payload ? payload.data : null;
  }

  function connect(handlers) {
    let delay = 500;
    let stopped = false;
    let socket = null;
    function open() {
      if (stopped) return;
      const proto = location.protocol === "https:" ? "wss" : "ws";
      socket = new WebSocket(proto + "://" + location.host + "/ws");
      socket.binaryType = "arraybuffer";
      socket.onopen = () => {
        delay = 500;
        if (handlers.onopen) handlers.onopen();
      };
      socket.onmessage = (event) => {
        if (typeof event.data === "string") {
          let message;
          try {
            message = JSON.parse(event.data);
          } catch (err) {
            return;
          }
          clock.observe(message.server_time_ms);
          if (message.data) clock.observe(message.data.server_time_ms);
          if (handlers.onjson) handlers.onjson(message);
          return;
        }
        const view = new DataView(event.data);
        const seq = view.getUint32(0, true);
        const age = view.getUint32(4, true);
        const url = URL.createObjectURL(new Blob([event.data.slice(8)], { type: "image/jpeg" }));
        if (handlers.onframe) handlers.onframe({ seq, age, url });
      };
      socket.onclose = () => {
        if (handlers.onclose) handlers.onclose();
        if (!stopped) setTimeout(open, delay);
        delay = Math.min(delay * 2, 8000);
      };
    }
    open();
    return {
      send(obj) {
        if (socket && socket.readyState === 1) socket.send(JSON.stringify(obj));
      },
      close() {
        stopped = true;
        if (socket) socket.close();
      },
    };
  }

  /* A page can take over E-STOP (the simulator stops its own robot). */
  const hooks = { estop: null };

  async function estop() {
    if (hooks.estop) {
      hooks.estop();
      return;
    }
    try {
      await api("POST", "/api/v1/estop", {});
      toast("E-STOP latched. Hold re-arm for 1 second after the floor is clear.", "error");
    } catch (err) {
      toast(err.message || "E-STOP failed", "error");
    }
  }

  function bindShell() {
    const button = document.getElementById("global-estop");
    if (button) button.addEventListener("click", estop);
    const drawer = document.getElementById("nav-drawer");
    const toggle = document.getElementById("nav-toggle");
    function setDrawer(open) {
      if (!drawer || !toggle) return;
      drawer.classList.toggle("hidden", !open);
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
    }
    if (toggle) toggle.addEventListener("click", () => setDrawer(true));
    ["nav-close", "nav-backdrop"].forEach((id) => {
      const node = document.getElementById(id);
      if (node) node.addEventListener("click", () => setDrawer(false));
    });
    document.addEventListener("keydown", (event) => {
      const page = document.body.dataset.page;
      const typing = event.target && /INPUT|TEXTAREA|SELECT/.test(event.target.tagName);
      if (event.key === "Escape") {
        if (drawer && !drawer.classList.contains("hidden")) {
          setDrawer(false);
          return;
        }
        if (page === "login") return;
        event.preventDefault();
        estop();
      } else if (event.code === "Space" && !typing && (page === "live" || page === "sim")) {
        event.preventDefault();
        estop();
      }
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", bindShell);
  else bindShell();

  root.RobotClient = { api, connect, csrf, clock, toast, estop, hooks };
})(typeof globalThis !== "undefined" ? globalThis : this);
