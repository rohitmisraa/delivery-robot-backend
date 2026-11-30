(function () {
  "use strict";
  const client = globalThis.RobotClient;

  function escape(value) {
    return String(value ?? "").replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));
  }

  const TONES = {
    ok: "border-emerald-500/50 bg-emerald-500/10 text-emerald-200",
    bad: "border-red-500/50 bg-red-500/10 text-red-200",
    warn: "border-amber-500/50 bg-amber-500/10 text-amber-200",
    info: "border-sky-500/50 bg-sky-500/10 text-sky-200",
    muted: "border-slate-600 text-slate-300",
  };

  function badge(text, tone) {
    return "<span class='inline-block rounded-full border px-2 py-0.5 text-xs " + (TONES[tone] || TONES.muted) + "'>" + escape(text) + "</span>";
  }

  function fmtTime(ms) {
    const value = Number(ms);
    if (!value) return "-";
    if (value > 1e11) return new Date(value).toLocaleString();
    return (value / 1000).toFixed(0) + " s since start";
  }

  /* columns: { label, value(row) } for text, or { label, html(row) } for trusted markup. */
  function table(rows, columns, empty) {
    if (!rows || !rows.length) return "<p class='text-sm text-slate-500'>" + escape(empty || "Nothing recorded yet.") + "</p>";
    const head = columns.map((col) => "<th class='px-2 py-1 font-medium'>" + escape(col.label) + "</th>").join("");
    const body = rows.map((row) => "<tr class='border-t border-slate-800'>" + columns.map((col) => "<td class='px-2 py-1.5 align-top'>" + (col.html ? col.html(row) : escape(col.value(row))) + "</td>").join("") + "</tr>").join("");
    return "<table class='w-full min-w-[28rem] text-left text-sm'><thead class='text-xs uppercase text-slate-500'><tr>" + head + "</tr></thead><tbody>" + body + "</tbody></table>";
  }

  function failure(host, err) {
    host.innerHTML = "<p class='text-sm text-red-300'>Could not load: " + escape(err.message || err) + "</p>";
  }

  async function bindLogin() {
    const form = document.getElementById("login-form");
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const data = new FormData(form);
      try {
        await client.api("POST", "/api/v1/auth/login", { username: data.get("username"), password: data.get("password") });
        const next = new URLSearchParams(location.search).get("next") || "/";
        location.href = next;
      } catch (err) {
        document.getElementById("login-error").textContent = err.message;
      }
    });
  }

  /* ---------- missions ---------- */

  const TYPE_HELP = {
    transport: "Drive to the pickup, wait for a load confirm, drive to the drop, wait, then return home.",
    delivery: "Drive to a table, hold there, then return home.",
    goto: "Visit each place in the order you tick them. Stops at the last one.",
    patrol: "Visit the places in order and start again, until you cancel.",
  };

  async function bindMissions() {
    const form = document.getElementById("mission-form");
    const now = document.getElementById("mission-now");
    const fields = document.getElementById("dest-fields");
    const typeSelect = document.getElementById("mission-type");
    let markers = [];
    let current = null;
    const nameOf = (id) => {
      if (id === null || id === undefined) return "-";
      const hit = markers.find((m) => Number(m.marker_id) === Number(id));
      return hit ? hit.name + " (#" + hit.marker_id + ")" : "Marker " + id;
    };

    function optionList(selectName, label, preferRole) {
      const wrap = document.createElement("label");
      wrap.className = "block text-xs text-slate-400";
      wrap.textContent = label;
      const select = document.createElement("select");
      select.name = selectName;
      select.className = "mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2 py-2 text-sm text-slate-100";
      const groups = {};
      markers.forEach((m) => {
        const key = m.scenario || "places";
        if (!groups[key]) {
          groups[key] = document.createElement("optgroup");
          groups[key].label = key;
          select.append(groups[key]);
        }
        const option = document.createElement("option");
        option.value = String(m.marker_id);
        option.textContent = m.name + " (#" + m.marker_id + ")";
        if (preferRole && m.role === preferRole) option.dataset.prefer = "1";
        groups[key].append(option);
      });
      const preferred = select.querySelector("option[data-prefer]");
      if (preferred) preferred.selected = true;
      wrap.append(select);
      return wrap;
    }

    function stopBoxes() {
      const box = document.createElement("div");
      box.className = "flex flex-wrap gap-2";
      markers.forEach((m) => {
        const label = document.createElement("label");
        label.className = "flex items-center gap-1.5 rounded-full border border-slate-700 bg-slate-950 px-3 py-1 text-xs text-slate-200";
        const input = document.createElement("input");
        input.type = "checkbox";
        input.name = "stop";
        input.value = String(m.marker_id);
        label.append(input, document.createTextNode(m.name + " (#" + m.marker_id + ")"));
        box.append(label);
      });
      return box;
    }

    function renderFields() {
      const type = typeSelect.value;
      document.getElementById("type-help").textContent = TYPE_HELP[type] || "";
      fields.textContent = "";
      if (!markers.length) {
        const note = document.createElement("p");
        note.className = "text-xs text-amber-300";
        note.textContent = "No places are defined yet. Add markers first.";
        fields.append(note);
        return;
      }
      if (type === "transport") {
        fields.append(optionList("pickup", "Pickup", "pickup"), optionList("drop", "Drop", "drop"));
      } else if (type === "delivery") {
        fields.append(optionList("table", "Table", "table"));
      } else {
        const hint = document.createElement("p");
        hint.className = "text-xs text-slate-400";
        hint.textContent = "Tick the places to visit, in order.";
        fields.append(hint, stopBoxes());
      }
    }

    function chosenMarkers() {
      const type = typeSelect.value;
      const value = (name) => {
        const node = fields.querySelector("[name='" + name + "']");
        return node ? Number(node.value) : NaN;
      };
      if (type === "transport") return [value("pickup"), value("drop")];
      if (type === "delivery") return [value("table")];
      return Array.from(fields.querySelectorAll("input[name='stop']:checked")).map((box) => Number(box.value));
    }

    function renderCurrent(mission) {
      current = mission;
      const phase = mission.phase || "idle";
      const finished = ["done", "failed", "halted", "cancelled"].indexOf(phase) >= 0;
      if (phase === "idle" || (!mission.active && !finished)) {
        now.innerHTML = "<p class='text-slate-400'>No active mission. Pick a type and places, then press Assign.</p>";
      } else {
        const tone = phase === "done" ? "ok" : finished ? "bad" : phase === "paused" || phase === "searching" ? "warn" : "info";
        const rows = [
          ["Type", escape(mission.type || "-")],
          ["Phase", badge(phase, tone)],
          ["Step", escape(mission.step_count ? Math.min(mission.index + 1, mission.step_count) + " of " + mission.step_count : "-")],
          ["Heading to", escape(nameOf(mission.target_marker))],
        ];
        if (mission.dwell_left_ms) rows.push(["Holding", escape((mission.dwell_left_ms / 1000).toFixed(1) + " s left")]);
        if (finished) rows.push(["Result", escape(mission.result || phase)]);
        now.innerHTML = "<dl class='grid grid-cols-[6.5rem_1fr] gap-x-2 gap-y-1 text-sm'>" + rows.map((r) => "<dt class='text-slate-500'>" + r[0] + "</dt><dd class='text-slate-100'>" + r[1] + "</dd>").join("") + "</dl>";
      }
      const active = !!mission.active;
      const states = {
        confirm: phase === "awaiting_confirm",
        pause: active && phase !== "paused" && phase !== "awaiting_confirm",
        resume: phase === "paused",
        cancel: active || phase === "paused",
      };
      document.querySelectorAll("[data-act]").forEach((button) => { button.disabled = !states[button.dataset.act]; });
    }

    async function show() {
      const mission = await client.api("GET", "/api/v1/missions");
      renderCurrent(mission);
      const host = document.getElementById("history-table");
      const history = await client.api("GET", "/api/v1/missions/history");
      host.innerHTML = table(history.missions, [
        { label: "Id", value: (row) => row.id },
        { label: "Type", value: (row) => row.type },
        { label: "Result", html: (row) => badge(row.result || row.phase || "-", row.result === "done" ? "ok" : row.result ? "bad" : "muted") },
        { label: "Updated", value: (row) => fmtTime(row.updated_ms) },
      ], "No missions have run yet.");
    }

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const ids = chosenMarkers();
      if (!ids.length || ids.some((id) => Number.isNaN(id))) {
        client.toast("Choose at least one place.", "error");
        return;
      }
      const dwell = Math.round(Number(new FormData(form).get("dwell_s") || 1) * 1000);
      try {
        await client.api("POST", "/api/v1/control/acquire", {});
        await client.api("POST", "/api/v1/missions", { type: typeSelect.value, markers: ids, dwell_ms: dwell });
        client.toast("Mission assigned");
        show();
      } catch (err) {
        client.toast(err.message, "error");
      }
    });
    document.querySelectorAll("[data-act]").forEach((button) => {
      button.addEventListener("click", async () => {
        try {
          if (!current || !current.id) throw new Error("no active mission");
          await client.api("POST", "/api/v1/control/acquire", {});
          await client.api("POST", "/api/v1/missions/" + encodeURIComponent(current.id) + "/" + button.dataset.act, {});
          show();
        } catch (err) {
          client.toast(err.message, "error");
        }
      });
    });
    typeSelect.addEventListener("change", renderFields);

    try {
      const data = await client.api("GET", "/api/v1/markers");
      markers = data.markers || [];
    } catch (err) {
      failure(fields, err);
    }
    renderFields();
    renderCurrent({ phase: "idle", active: false });
    show().catch((err) => failure(now, err));
    setInterval(() => show().catch(() => {}), 2000);
  }

  /* ---------- trials ---------- */

  async function bindTrials() {
    const source = document.getElementById("trial-source");
    const exportLink = document.querySelector("a[href*='export.csv']");
    async function load() {
      const data = await client.api("GET", "/api/v1/trials?source=" + encodeURIComponent(source.value));
      const rows = data.trials || [];
      const pending = rows.filter((row) => row.pass === null || row.pass === undefined).length;
      const passed = rows.filter((row) => row.pass === 1 || row.pass === true).length;
      const failed = rows.filter((row) => row.pass === 0 || row.pass === false).length;
      const card = (label, value, tone) => "<div class='rounded-xl border px-3 py-2 " + TONES[tone] + "'><div class='text-2xl font-semibold'>" + value + "</div><div class='text-xs uppercase tracking-wide opacity-80'>" + label + "</div></div>";
      document.getElementById("trial-summary").innerHTML = card("Passed", passed, "ok") + card("Failed", failed, failed ? "bad" : "muted") + card("Pending", pending, pending ? "warn" : "muted") + card("Rows", rows.length, "info");
      document.getElementById("trial-table").innerHTML = table(rows, [
        { label: "Code", html: (row) => "<span class='font-mono font-semibold text-slate-100'>" + escape(row.code) + "</span>" },
        { label: "Run", value: (row) => row.run_no },
        { label: "Metric", value: (row) => row.metric },
        { label: "Value", value: (row) => (row.value === null || row.value === undefined ? "-" : row.value) },
        { label: "Result", html: (row) => (row.pass === null || row.pass === undefined ? badge("pending", "warn") : row.pass ? badge("pass", "ok") : badge("fail", "bad")) },
        { label: "Source", html: (row) => badge(row.source === "real" ? "hardware" : row.source, row.source === "real" ? "info" : "muted") },
        { label: "Note", value: (row) => row.note },
      ], "No trial rows yet. Run python tools/run_software_trials.py to record the simulation evidence.");
      const report = await client.api("GET", "/api/v1/report/tables?source=" + encodeURIComponent(source.value === "all" ? "" : source.value));
      document.getElementById("trial-report").textContent = report.markdown;
    }
    source.addEventListener("change", () => {
      exportLink.href = "/api/v1/trials/export.csv?source=" + encodeURIComponent(source.value);
      load().catch((err) => failure(document.getElementById("trial-table"), err));
    });
    exportLink.href = "/api/v1/trials/export.csv?source=" + encodeURIComponent(source.value);
    load().catch((err) => failure(document.getElementById("trial-table"), err));
  }

  /* ---------- vision ---------- */

  async function bindVision() {
    const meta = document.getElementById("vision-meta");
    const image = document.getElementById("vision-frame");
    const empty = document.getElementById("vision-empty");
    const save = document.createElement("button");
    save.className = "mt-3 rounded-lg bg-cyan-700 px-3 py-2 text-sm font-semibold hover:bg-cyan-600";
    save.textContent = "Save frame to dataset";
    save.addEventListener("click", async () => {
      try {
        const data = await client.api("POST", "/api/v1/vision/save", {});
        client.toast("Saved " + data.path);
      } catch (err) {
        client.toast(err.message, "error");
      }
    });
    meta.parentElement.appendChild(save);
    async function tick() {
      try {
        const state = await client.api("GET", "/api/v1/state");
        const recent = await client.api("GET", "/api/v1/vision/recent");
        const frames = (recent.frames || []).slice(0, 8);
        meta.textContent = !state.scene && !frames.length
          ? "No detections yet. They show up here once the camera sends a frame."
          : JSON.stringify({ scene: state.scene, recent: frames }, null, 2);
      } catch (err) {
        meta.textContent = err.message;
      }
      try {
        const response = await fetch("/api/v1/frame.jpg?t=" + Date.now(), { credentials: "same-origin" });
        if (!response.ok) throw new Error("no frame");
        const blob = await response.blob();
        const old = image.dataset.url;
        image.dataset.url = URL.createObjectURL(blob);
        image.src = image.dataset.url;
        image.classList.remove("hidden");
        if (empty) empty.classList.add("hidden");
        if (old) URL.revokeObjectURL(old);
      } catch (err) {
        image.classList.add("hidden");
        if (empty) empty.classList.remove("hidden");
      }
    }
    setInterval(tick, 1000);
    tick();
  }

  /* ---------- logs ---------- */

  async function bindLogs() {
    const host = document.getElementById("log-tables");
    const search = document.createElement("input");
    search.placeholder = "Filter by type, reason or text";
    search.className = "mb-3 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100";
    host.appendChild(search);
    const eventsHost = document.createElement("div");
    const cyclesHost = document.createElement("div");
    const incidentsHost = document.createElement("div");
    [eventsHost, cyclesHost, incidentsHost].forEach((node) => { node.className = "overflow-x-auto"; });
    host.append(eventsHost, cyclesHost, incidentsHost);
    async function load() {
      const [events, cycles, incidents] = await Promise.all([
        client.api("GET", "/api/v1/events"),
        client.api("GET", "/api/v1/logs/cycles"),
        client.api("GET", "/api/v1/incidents"),
      ]);
      const q = search.value.toLowerCase();
      const eventRows = (events.events || []).filter((row) => JSON.stringify(row).toLowerCase().includes(q));
      eventsHost.innerHTML = "<h2 class='mb-2 font-semibold'>Events</h2>" + table(eventRows, [
        { label: "Time", value: (row) => fmtTime(row.ts_ms) },
        { label: "Level", html: (row) => badge(row.level, row.level === "error" ? "bad" : row.level === "warn" ? "warn" : "muted") },
        { label: "Type", value: (row) => row.type },
        { label: "Payload", value: (row) => JSON.stringify(row.payload) },
      ], "No events match.");
      cyclesHost.innerHTML = "<h2 class='mb-2 mt-4 font-semibold'>Recent decisions</h2>" + table((cycles.cycles || []).filter((row) => JSON.stringify(row).toLowerCase().includes(q)), [
        { label: "Seq", value: (row) => row.seq },
        { label: "Reason", value: (row) => row.reason },
        { label: "Mode", value: (row) => row.mode },
        { label: "Mission", value: (row) => row.mission_state },
      ], "No decisions logged yet. They appear once a device sends sensor data.");
      incidentsHost.innerHTML = "<h2 class='mb-2 mt-4 font-semibold'>Incidents</h2>" + table(incidents.incidents || [], [
        { label: "Time", value: (row) => fmtTime(row.ts_ms) },
        { label: "Reason", value: (row) => row.reason },
        { label: "Detail", value: (row) => row.detail },
      ], "No incidents. That is good.");
    }
    search.addEventListener("input", () => load().catch((err) => failure(eventsHost, err)));
    load().catch((err) => failure(eventsHost, err));
  }

  /* ---------- devices ---------- */

  async function bindDevices() {
    const form = document.getElementById("device-form");
    const card = document.getElementById("token-card");
    const tokenBox = document.getElementById("new-token");
    const host = document.getElementById("device-table");

    function showToken(text) {
      tokenBox.textContent = text;
      card.classList.remove("hidden");
      card.scrollIntoView({ block: "nearest" });
    }
    document.getElementById("hide-token").addEventListener("click", () => {
      tokenBox.textContent = "";
      card.classList.add("hidden");
    });
    document.getElementById("copy-token").addEventListener("click", async () => {
      const token = (tokenBox.dataset.token || "").trim();
      try {
        await navigator.clipboard.writeText(token);
        client.toast("Token copied");
      } catch (err) {
        const range = document.createRange();
        range.selectNodeContents(tokenBox);
        const selection = getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        client.toast("Press Ctrl+C to copy the selected token");
      }
    });

    async function load() {
      const data = await client.api("GET", "/api/v1/devices");
      host.textContent = "";
      const rows = data.devices || [];
      if (!rows.length) {
        host.innerHTML = "<p class='text-sm text-slate-500'>No devices yet. Create one on the left, then paste its token into the firmware.</p>";
        return;
      }
      const wrap = document.createElement("div");
      wrap.innerHTML = table(rows, [
        { label: "Id", value: (row) => row.id },
        { label: "Name", value: (row) => row.name },
        { label: "Role", value: (row) => row.role },
        { label: "Kind", value: (row) => row.kind },
        { label: "Firmware", value: (row) => row.fw || "-" },
        { label: "Config", value: (row) => row.cfg_hash || "-" },
        { label: "State", html: (row) => (row.revoked ? badge("revoked", "bad") : badge("active", "ok")) },
        { label: "", html: (row) => "<div class='flex gap-1.5'><button data-rotate='" + escape(row.id) + "' class='rounded border border-slate-700 px-2 py-1 text-xs hover:bg-slate-800'>Rotate</button><button data-revoke='" + escape(row.id) + "' class='rounded border border-red-500/50 px-2 py-1 text-xs text-red-200 hover:bg-red-950/40'>Revoke</button></div>" },
      ]);
      host.append(wrap);
      wrap.querySelectorAll("[data-rotate]").forEach((button) => button.addEventListener("click", async () => {
        try {
          const created = await client.api("POST", "/api/v1/devices/" + button.dataset.rotate + "/rotate", {});
          tokenBox.dataset.token = created.token;
          showToken("Device " + button.dataset.rotate + " new token:\n" + created.token + "\n\nAuthorization: Bearer " + created.token);
        } catch (err) {
          client.toast(err.message, "error");
        }
      }));
      wrap.querySelectorAll("[data-revoke]").forEach((button) => button.addEventListener("click", async () => {
        if (!confirm("Revoke device " + button.dataset.revoke + "? It will stop working immediately.")) return;
        try {
          await client.api("POST", "/api/v1/devices/" + button.dataset.revoke + "/revoke", {});
          load();
        } catch (err) {
          client.toast(err.message, "error");
        }
      }));
    }

    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const data = new FormData(form);
      try {
        const created = await client.api("POST", "/api/v1/devices", { name: data.get("name"), role: data.get("role"), kind: data.get("kind") });
        tokenBox.dataset.token = created.token;
        showToken("Token:\n" + created.token + "\n\nAuthorization: Bearer " + created.token);
        form.reset();
        load();
      } catch (err) {
        client.toast(err.message, "error");
      }
    });
    load().catch((err) => failure(host, err));
  }

  /* ---------- settings ---------- */

  async function bindSettings() {
    const config = await client.api("GET", "/api/v1/config");
    document.getElementById("settings-config").textContent = JSON.stringify(config, null, 2);
    const host = document.getElementById("settings-keys");
    async function loadKeys(note) {
      const keys = await client.api("GET", "/api/v1/auth/keys");
      host.textContent = "";
      const list = document.createElement("div");
      list.className = "overflow-x-auto";
      list.innerHTML = "<h2 class='mb-2 font-semibold'>API keys</h2>" + table(keys.keys, [
        { label: "Id", value: (row) => row.id },
        { label: "Name", value: (row) => row.name },
        { label: "Scopes", value: (row) => row.scopes },
        { label: "State", html: (row) => (row.revoked ? badge("revoked", "bad") : badge("active", "ok")) },
      ], "No API keys yet.");
      const form = document.createElement("form");
      form.className = "mt-3 flex flex-wrap gap-2";
      form.innerHTML = "<input name='name' required placeholder='key name' class='rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-sm text-slate-100'><button class='rounded-lg bg-cyan-700 px-3 py-1.5 text-sm font-semibold hover:bg-cyan-600'>Create key</button>";
      form.addEventListener("submit", async (event) => {
        event.preventDefault();
        try {
          const created = await client.api("POST", "/api/v1/auth/keys", { name: new FormData(form).get("name"), scopes: "read,control" });
          loadKeys("Key shown once: " + created.token);
        } catch (err) {
          client.toast(err.message, "error");
        }
      });
      host.append(list, form);
      if (note) {
        const box = document.createElement("pre");
        box.className = "mt-3 whitespace-pre-wrap break-all rounded-lg border border-amber-500/40 bg-slate-950 p-3 font-mono text-xs text-amber-100";
        box.textContent = note;
        host.append(box);
      }
    }
    await loadKeys("");
  }

  document.addEventListener("DOMContentLoaded", () => {
    const page = document.body.dataset.page;
    const jobs = { login: bindLogin, missions: bindMissions, trials: bindTrials, vision: bindVision, logs: bindLogs, devices: bindDevices, settings: bindSettings };
    if (jobs[page]) jobs[page]().catch((err) => client.toast(err.message, "error"));
  });
})();
