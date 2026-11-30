/* Canvas drawing for the simulator. Reads state and draws; never changes it. */
(function (root) {
  "use strict";
  const View = () => root.RobotSimView;
  const World = () => root.RobotWorld;

  const TAU = Math.PI * 2;

  function hexRgb(color) {
    let c = String(color).replace("#", "");
    if (c.length === 3) c = c.split("").map((x) => x + x).join("");
    return [parseInt(c.slice(0, 2), 16), parseInt(c.slice(2, 4), 16), parseInt(c.slice(4, 6), 16)];
  }

  function mix(a, b, t) {
    const x = hexRgb(a);
    const y = hexRgb(b);
    return "rgb(" + x.map((v, i) => Math.round(v + (y[i] - v) * t)).join(",") + ")";
  }

  function rgba(color, alpha) {
    const x = hexRgb(color);
    return "rgba(" + x[0] + "," + x[1] + "," + x[2] + "," + alpha + ")";
  }

  function arucoBits(id) {
    let s = (Number(id) * 2654435761 + 12345) >>> 0;
    const bits = [];
    for (let i = 0; i < 16; i += 1) {
      s = (Math.imul(s, 1664525) + 1013904223) >>> 0;
      bits.push((s >>> 16) & 1);
    }
    return bits;
  }

  const TONE = { ok: "#22c55e", info: "#38bdf8", warn: "#f59e0b", danger: "#ef4444", muted: "#94a3b8" };
  const ROLE = { home: "#22c55e", pickup: "#38bdf8", drop: "#f59e0b", table: "#2dd4bf" };

  function create(canvas) {
    const ctx = canvas.getContext("2d");
    const L = { scale: 1, ox: 0, oy: 0, w: 0, h: 0, dpr: 1, sw: 800, sh: 600 };
    const wheel = { l: 0, r: 0 };
    let last = null;

    function sx(x) {
      return L.ox + x * L.scale;
    }
    function sy(y) {
      return L.oy + (L.sh - y) * L.scale;
    }
    function rectPx(r) {
      return { x: sx(r.x), y: sy(r.y + r.h), w: r.w * L.scale, h: r.h * L.scale };
    }

    function layout(scenario) {
      const dpr = root.devicePixelRatio || 1;
      const cw = canvas.clientWidth;
      const ch = canvas.clientHeight;
      if (!cw || !ch) return false;
      const pw = Math.round(cw * dpr);
      const ph = Math.round(ch * dpr);
      if (canvas.width !== pw || canvas.height !== ph) {
        canvas.width = pw;
        canvas.height = ph;
      }
      L.dpr = dpr;
      L.w = cw;
      L.h = ch;
      L.sw = scenario ? scenario.width : 800;
      L.sh = scenario ? scenario.height : 600;
      L.scale = Math.min(cw / (L.sw + 60), ch / (L.sh + 60));
      L.ox = (cw - L.sw * L.scale) / 2;
      L.oy = (ch - L.sh * L.scale) / 2;
      return true;
    }

    function path(r, rad) {
      const k = Math.min(rad, r.w / 2, r.h / 2);
      ctx.beginPath();
      ctx.moveTo(r.x + k, r.y);
      ctx.arcTo(r.x + r.w, r.y, r.x + r.w, r.y + r.h, k);
      ctx.arcTo(r.x + r.w, r.y + r.h, r.x, r.y + r.h, k);
      ctx.arcTo(r.x, r.y + r.h, r.x, r.y, k);
      ctx.arcTo(r.x, r.y, r.x + r.w, r.y, k);
      ctx.closePath();
    }

    function box(r, fill, stroke, rad, lw) {
      path(r, rad);
      ctx.fillStyle = fill;
      ctx.fill();
      if (stroke) {
        ctx.lineWidth = lw || 1;
        ctx.strokeStyle = stroke;
        ctx.stroke();
      }
    }

    function shadow(r, rad) {
      const o = 3 * L.scale;
      path({ x: r.x + o, y: r.y + o, w: r.w, h: r.h }, rad);
      ctx.fillStyle = "rgba(2,6,23,0.35)";
      ctx.fill();
    }

    function text(str, x, y, size, color, align, weight) {
      ctx.font = (weight || 600) + " " + size + "px system-ui, sans-serif";
      ctx.fillStyle = color;
      ctx.textAlign = align || "center";
      ctx.textBaseline = "middle";
      ctx.fillText(str, x, y);
    }

    function pill(str, x, y, color, size) {
      ctx.font = "600 " + size + "px system-ui, sans-serif";
      const w = ctx.measureText(str).width + size * 1.1;
      const h = size * 1.7;
      const r = { x: x - w / 2, y: y - h / 2, w, h };
      box(r, "rgba(2,6,23,0.82)", color, h / 2, 1);
      text(str, x, y + 0.5, size, "#e2e8f0", "center", 600);
    }

    /* ----- floor ----- */
    function floorZone(zone) {
      const r = rectPx(zone);
      ctx.save();
      ctx.beginPath();
      ctx.rect(r.x, r.y, r.w, r.h);
      ctx.clip();
      const tint = zone.tint || "#64748b";
      if (zone.floor === "wood") {
        const row = 18;
        let i = 0;
        for (let y = zone.y; y < zone.y + zone.h; y += row) {
          const p = rectPx({ x: zone.x, y, w: zone.w, h: row });
          ctx.fillStyle = mix(tint, "#f3d9b1", i % 2 ? 0.38 : 0.3);
          ctx.fillRect(p.x, p.y, p.w, p.h);
          ctx.strokeStyle = rgba("#2b1608", 0.35);
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.moveTo(p.x, p.y + p.h);
          ctx.lineTo(p.x + p.w, p.y + p.h);
          ctx.stroke();
          for (let x = zone.x + ((i * 47) % 130); x < zone.x + zone.w; x += 130) {
            const jx = sx(x);
            ctx.beginPath();
            ctx.moveTo(jx, p.y);
            ctx.lineTo(jx, p.y + p.h);
            ctx.stroke();
          }
          i += 1;
        }
      } else if (zone.floor === "tile") {
        const size = 30;
        for (let ty = 0; ty * size < zone.h; ty += 1) {
          for (let tx = 0; tx * size < zone.w; tx += 1) {
            const p = rectPx({ x: zone.x + tx * size, y: zone.y + ty * size, w: size, h: size });
            ctx.fillStyle = (tx + ty) % 2 ? mix(tint, "#ffffff", 0.45) : mix(tint, "#94a3b8", 0.2);
            ctx.fillRect(p.x, p.y, p.w + 0.5, p.h + 0.5);
          }
        }
      } else if (zone.floor === "concrete") {
        ctx.fillStyle = mix(tint, "#0f172a", 0.55);
        ctx.fillRect(r.x, r.y, r.w, r.h);
        ctx.strokeStyle = "rgba(148,163,184,0.18)";
        ctx.lineWidth = 1;
        for (let x = zone.x; x <= zone.x + zone.w; x += 200) {
          ctx.beginPath();
          ctx.moveTo(sx(x), r.y);
          ctx.lineTo(sx(x), r.y + r.h);
          ctx.stroke();
        }
        for (let y = zone.y; y <= zone.y + zone.h; y += 200) {
          ctx.beginPath();
          ctx.moveTo(r.x, sy(y));
          ctx.lineTo(r.x + r.w, sy(y));
          ctx.stroke();
        }
      } else if (zone.floor === "epoxy") {
        ctx.fillStyle = rgba(tint, 0.2);
        ctx.fillRect(r.x, r.y, r.w, r.h);
        ctx.strokeStyle = rgba(tint, 0.8);
        ctx.lineWidth = 2;
        ctx.setLineDash([6, 4]);
        ctx.strokeRect(r.x + 1, r.y + 1, r.w - 2, r.h - 2);
        ctx.setLineDash([]);
      } else if (zone.floor === "mat") {
        ctx.fillStyle = mix(tint, "#000000", 0.25);
        ctx.fillRect(r.x, r.y, r.w, r.h);
        ctx.strokeStyle = "rgba(226,232,240,0.12)";
        ctx.lineWidth = 1;
        const step = 8 * L.scale;
        for (let d = -r.h; d < r.w; d += step) {
          ctx.beginPath();
          ctx.moveTo(r.x + d, r.y + r.h);
          ctx.lineTo(r.x + d + r.h, r.y);
          ctx.stroke();
        }
      } else {
        ctx.fillStyle = tint;
        ctx.fillRect(r.x, r.y, r.w, r.h);
      }
      ctx.restore();
    }

    function zoneLabel(zone) {
      if (!zone.label_at) return;
      text(String(zone.name).toUpperCase(), sx(zone.label_at.x), sy(zone.label_at.y), Math.max(8, 10 * L.scale), "rgba(248,250,252,0.62)", "center", 700);
    }

    /* ----- solid things ----- */
    function wallRect(rect) {
      const r = rectPx(rect);
      ctx.fillStyle = "#1e293b";
      ctx.fillRect(r.x, r.y, r.w, r.h);
      ctx.strokeStyle = "#64748b";
      ctx.lineWidth = 1;
      ctx.strokeRect(r.x, r.y, r.w, r.h);
    }

    function rack(rect) {
      const r = rectPx(rect);
      shadow(r, 2);
      box(r, "#334155", "#0f172a", 2, 1.5);
      const inner = { x: r.x + 3 * L.scale, y: r.y + 3 * L.scale, w: r.w - 6 * L.scale, h: r.h - 6 * L.scale };
      box(inner, "#1e293b", null, 1);
      ctx.strokeStyle = "#475569";
      ctx.lineWidth = 1;
      const bays = Math.max(2, Math.round(rect.w / 40));
      for (let i = 1; i < bays; i += 1) {
        const x = inner.x + (inner.w * i) / bays;
        ctx.beginPath();
        ctx.moveTo(x, inner.y);
        ctx.lineTo(x, inner.y + inner.h);
        ctx.stroke();
      }
      const post = 5 * L.scale;
      ctx.fillStyle = "#f97316";
      for (let i = 0; i <= bays; i += 1) {
        const x = r.x + ((r.w - post) * i) / bays;
        ctx.fillRect(x, r.y, post, 3 * L.scale);
        ctx.fillRect(x, r.y + r.h - 3 * L.scale, post, 3 * L.scale);
      }
    }

    function table(rect) {
      const r = rectPx(rect);
      shadow(r, 8 * L.scale);
      box(r, "#f1f5f9", "#94a3b8", 8 * L.scale, 1.5);
      const inner = { x: r.x + 4 * L.scale, y: r.y + 4 * L.scale, w: r.w - 8 * L.scale, h: r.h - 8 * L.scale };
      box(inner, "#e2e8f0", "rgba(148,163,184,0.5)", 6 * L.scale, 1);
    }

    function door(rect) {
      const r = rectPx(rect);
      shadow(r, 2);
      box(r, "#7dd3fc", "#0c4a6e", 2, 2);
      ctx.fillStyle = "rgba(255,255,255,0.35)";
      ctx.fillRect(r.x + r.w * 0.2, r.y + 3, r.w * 0.2, r.h - 6);
      ctx.fillStyle = "#0c4a6e";
      ctx.fillRect(r.x + r.w * 0.8, r.y + r.h * 0.45, 2.5, r.h * 0.1);
      text("DOOR", r.x + r.w / 2, r.y - 8, Math.max(8, 9 * L.scale), "rgba(226,232,240,0.7)", "center", 700);
    }

    /* ----- decor ----- */
    const FLOOR_DECOR = { rug: 1, lane: 1, pad: 1, hazard: 1 };
    const TOP_DECOR = { setting: 1, shelfbox: 1, crate: 1 };

    function decorItem(d) {
      const r = rectPx(d);
      const s = L.scale;
      switch (d.kind) {
        case "rug": {
          box(r, mix(d.color || "#7f1d1d", "#000000", 0.1), null, 10 * s);
          box({ x: r.x + 6 * s, y: r.y + 6 * s, w: r.w - 12 * s, h: r.h - 12 * s }, "rgba(0,0,0,0)", "rgba(254,243,199,0.55)", 6 * s, 1.5);
          box({ x: r.x + 12 * s, y: r.y + 12 * s, w: r.w - 24 * s, h: r.h - 24 * s }, "rgba(0,0,0,0)", "rgba(254,243,199,0.25)", 4 * s, 1);
          break;
        }
        case "lane": {
          ctx.strokeStyle = "#facc15";
          ctx.lineWidth = Math.max(2, 3 * s);
          ctx.setLineDash([10 * s, 8 * s]);
          ctx.beginPath();
          ctx.moveTo(r.x, r.y + r.h / 2);
          ctx.lineTo(r.x + r.w, r.y + r.h / 2);
          ctx.stroke();
          ctx.setLineDash([]);
          break;
        }
        case "pad": {
          box(r, "rgba(250,204,21,0.07)", "#facc15", 3 * s, 1.5);
          if (d.label) text(d.label.toUpperCase(), r.x + r.w / 2, r.y + r.h + 9 * s, Math.max(7, 8 * s), "rgba(250,204,21,0.8)", "center", 700);
          break;
        }
        case "hazard": {
          ctx.save();
          path(r, 2);
          ctx.clip();
          ctx.fillStyle = "rgba(15,23,42,0.5)";
          ctx.fillRect(r.x, r.y, r.w, r.h);
          ctx.strokeStyle = "rgba(250,204,21,0.55)";
          ctx.lineWidth = 6 * s;
          for (let k = -r.h; k < r.w + r.h; k += 22 * s) {
            ctx.beginPath();
            ctx.moveTo(r.x + k, r.y + r.h);
            ctx.lineTo(r.x + k + r.h, r.y);
            ctx.stroke();
          }
          ctx.restore();
          box(r, "rgba(0,0,0,0)", "rgba(250,204,21,0.8)", 2, 1.5);
          if (d.label) text(d.label.toUpperCase(), r.x + r.w / 2, r.y + r.h / 2, Math.max(7, 9 * s), "#fef3c7", "center", 800);
          break;
        }
        case "fridge": {
          shadow(r, 3);
          box(r, "#e2e8f0", "#64748b", 3, 1.5);
          ctx.fillStyle = "#64748b";
          ctx.fillRect(r.x + r.w * 0.5 - 1, r.y + r.h * 0.2, 2, r.h * 0.6);
          text(d.label, r.x + r.w / 2, r.y + r.h - 6, Math.max(7, 7 * s), "#334155", "center", 700);
          break;
        }
        case "stove": {
          shadow(r, 3);
          box(r, "#1e293b", "#0f172a", 3, 1.5);
          [[0.28, 0.32], [0.72, 0.32], [0.28, 0.72], [0.72, 0.72]].forEach((p) => {
            ctx.beginPath();
            ctx.arc(r.x + r.w * p[0], r.y + r.h * p[1], Math.min(r.w, r.h) * 0.17, 0, TAU);
            ctx.strokeStyle = "#f97316";
            ctx.lineWidth = 1.5;
            ctx.stroke();
          });
          break;
        }
        case "sink": {
          shadow(r, 3);
          box(r, "#cbd5e1", "#64748b", 3, 1.5);
          box({ x: r.x + r.w * 0.15, y: r.y + r.h * 0.2, w: r.w * 0.7, h: r.h * 0.6 }, "#94a3b8", "#475569", 4, 1);
          ctx.fillStyle = "#475569";
          ctx.fillRect(r.x + r.w * 0.47, r.y + 1, 2.5, r.h * 0.22);
          break;
        }
        case "counter": {
          shadow(r, 3);
          box(r, "#94a3b8", "#475569", 3, 1.5);
          box({ x: r.x + 2, y: r.y + 2, w: r.w - 4, h: r.h - 4 }, "#cbd5e1", null, 2);
          if (d.label) text(d.label.toUpperCase(), r.x + r.w / 2, r.y + r.h / 2, Math.max(7, 7 * s), "#334155", "center", 700);
          break;
        }
        case "chair": {
          shadow(r, 5 * s);
          box(r, "#b45309", "#78350f", 5 * s, 1.5);
          box({ x: r.x + r.w * 0.18, y: r.y + r.h * 0.18, w: r.w * 0.64, h: r.h * 0.64 }, "#d97706", null, 4 * s);
          break;
        }
        case "plant": {
          const cx = r.x + r.w / 2;
          const cy = r.y + r.h / 2;
          ctx.fillStyle = "rgba(2,6,23,0.3)";
          ctx.beginPath();
          ctx.arc(cx + 2, cy + 2, r.w / 2, 0, TAU);
          ctx.fill();
          for (let k = 0; k < 7; k += 1) {
            const a = (k / 7) * TAU;
            ctx.fillStyle = k % 2 ? "#15803d" : "#16a34a";
            ctx.beginPath();
            ctx.ellipse(cx + Math.cos(a) * r.w * 0.22, cy + Math.sin(a) * r.w * 0.22, r.w * 0.26, r.w * 0.14, a, 0, TAU);
            ctx.fill();
          }
          ctx.fillStyle = "#b45309";
          ctx.beginPath();
          ctx.arc(cx, cy, r.w * 0.12, 0, TAU);
          ctx.fill();
          break;
        }
        case "window": {
          box(r, "#7dd3fc", "#e2e8f0", 1, 1.5);
          break;
        }
        case "rolldoor": {
          box(r, "#a8a29e", "#44403c", 2, 1.5);
          ctx.strokeStyle = "rgba(68,64,60,0.7)";
          ctx.lineWidth = 1;
          for (let y = r.y + 6; y < r.y + r.h; y += 8) {
            ctx.beginPath();
            ctx.moveTo(r.x, y);
            ctx.lineTo(r.x + r.w, y);
            ctx.stroke();
          }
          if (d.label) text(d.label.toUpperCase(), r.x - 4, r.y + r.h / 2, Math.max(7, 8 * s), "rgba(226,232,240,0.7)", "right", 700);
          break;
        }
        case "pallet": {
          shadow(r, 2);
          box(r, "#a16207", "#713f12", 2, 1.5);
          ctx.strokeStyle = "rgba(113,63,18,0.7)";
          for (let k = 1; k < 5; k += 1) {
            ctx.beginPath();
            ctx.moveTo(r.x + (r.w * k) / 5, r.y);
            ctx.lineTo(r.x + (r.w * k) / 5, r.y + r.h);
            ctx.stroke();
          }
          box({ x: r.x + r.w * 0.12, y: r.y + r.h * 0.14, w: r.w * 0.76, h: r.h * 0.72 }, "#d97706", "#92400e", 2, 1);
          ctx.strokeStyle = "#92400e";
          ctx.beginPath();
          ctx.moveTo(r.x + r.w * 0.12, r.y + r.h * 0.5);
          ctx.lineTo(r.x + r.w * 0.88, r.y + r.h * 0.5);
          ctx.stroke();
          break;
        }
        case "conveyor": {
          shadow(r, 2);
          box(r, "#1f2937", "#0f172a", 2, 1.5);
          ctx.strokeStyle = "#374151";
          ctx.lineWidth = 1;
          for (let x = r.x + 6; x < r.x + r.w; x += 8) {
            ctx.beginPath();
            ctx.moveTo(x, r.y + 2);
            ctx.lineTo(x, r.y + r.h - 2);
            ctx.stroke();
          }
          if (d.label) text(d.label.toUpperCase(), r.x + r.w / 2, r.y + r.h + 8 * s, Math.max(7, 7 * s), "rgba(226,232,240,0.6)", "center", 700);
          break;
        }
        case "sign": {
          box(r, "rgba(2,6,23,0.55)", "rgba(148,163,184,0.5)", 3, 1);
          text(d.label || "", r.x + r.w / 2, r.y + r.h / 2, Math.max(7, 9 * s), "rgba(226,232,240,0.85)", "center", 800);
          break;
        }
        case "setting": {
          const cx = r.x + r.w / 2;
          const cy = r.y + r.h / 2;
          ctx.fillStyle = "#ffffff";
          ctx.strokeStyle = "#94a3b8";
          ctx.lineWidth = 1;
          ctx.beginPath();
          ctx.arc(cx, cy, 8 * s, 0, TAU);
          ctx.fill();
          ctx.stroke();
          ctx.beginPath();
          ctx.arc(cx, cy, 5 * s, 0, TAU);
          ctx.stroke();
          ctx.fillStyle = "#64748b";
          ctx.fillRect(cx - 14 * s, cy - 5 * s, 2 * s, 10 * s);
          ctx.fillRect(cx + 12 * s, cy - 5 * s, 2 * s, 10 * s);
          ctx.fillStyle = "#ef4444";
          ctx.beginPath();
          ctx.arc(cx, cy - 15 * s, 2.5 * s, 0, TAU);
          ctx.fill();
          break;
        }
        case "shelfbox": {
          box(r, "#b45309", "#78350f", 1, 1);
          ctx.fillStyle = "rgba(254,243,199,0.6)";
          ctx.fillRect(r.x + r.w * 0.4, r.y, r.w * 0.2, r.h);
          break;
        }
        case "crate": {
          box(r, "#b45309", "#78350f", 1, 1);
          ctx.strokeStyle = "#78350f";
          ctx.beginPath();
          ctx.moveTo(r.x, r.y);
          ctx.lineTo(r.x + r.w, r.y + r.h);
          ctx.moveTo(r.x + r.w, r.y);
          ctx.lineTo(r.x, r.y + r.h);
          ctx.stroke();
          break;
        }
        default:
          break;
      }
    }

    /* ----- markers ----- */
    function aruco(cx, cy, size, id) {
      ctx.fillStyle = "#f8fafc";
      ctx.fillRect(cx - size / 2, cy - size / 2, size, size);
      const inner = size * 0.84;
      const x0 = cx - inner / 2;
      const y0 = cy - inner / 2;
      ctx.fillStyle = "#020617";
      ctx.fillRect(x0, y0, inner, inner);
      const cell = inner / 6;
      const bits = arucoBits(id);
      ctx.fillStyle = "#f8fafc";
      for (let i = 0; i < 16; i += 1) {
        if (!bits[i]) continue;
        const col = i % 4;
        const row = Math.floor(i / 4);
        ctx.fillRect(x0 + cell * (col + 1), y0 + cell * (row + 1), cell, cell);
      }
    }

    function marker(m, opts, cfg) {
      const px = sx(m.x);
      const py = sy(m.y);
      const color = ROLE[m.role] || "#2dd4bf";
      const arrive = Number((cfg && cfg.ARRIVE_CM) || 40) * L.scale;
      ctx.save();
      ctx.beginPath();
      ctx.arc(px, py, arrive, 0, TAU);
      ctx.fillStyle = rgba(color, 0.07);
      ctx.fill();
      ctx.setLineDash([4, 5]);
      ctx.lineWidth = 1;
      ctx.strokeStyle = rgba(color, 0.5);
      ctx.stroke();
      ctx.restore();
      const size = Math.max(14, 20 * L.scale);
      ctx.fillStyle = "rgba(2,6,23,0.4)";
      ctx.fillRect(px - size / 2 + 2, py - size / 2 + 2, size, size);
      aruco(px, py, size, m.id);
      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      ctx.strokeRect(px - size / 2 - 1, py - size / 2 - 1, size + 2, size + 2);
      pill(m.name + "  #" + m.id, px, py + size / 2 + 12, color, Math.max(9, 10 * L.scale));
      if (opts.hover) {
        ctx.beginPath();
        ctx.arc(px, py, arrive + 6, 0, TAU);
        ctx.strokeStyle = "#f8fafc";
        ctx.lineWidth = 2;
        ctx.stroke();
      }
    }

    /* ----- people ----- */
    function person(actor, t, scenario) {
      const pos = World().actorPosition(actor, t);
      const ahead = World().actorPosition(actor, t + 0.25);
      let ang = Math.atan2(ahead.y - pos.y, ahead.x - pos.x);
      if (Math.hypot(ahead.x - pos.x, ahead.y - pos.y) < 1e-6) ang = 0;
      const px = sx(pos.x);
      const py = sy(pos.y);
      const worker = (scenario && scenario.theme) === "factory";
      ctx.save();
      ctx.beginPath();
      ctx.arc(px, py, actor.radius * L.scale, 0, TAU);
      ctx.setLineDash([3, 4]);
      ctx.strokeStyle = "rgba(244,114,182,0.35)";
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.translate(px, py);
      ctx.rotate(-ang);
      ctx.scale(L.scale, L.scale);
      const swing = Math.sin(t * 6) * 3;
      ctx.fillStyle = "rgba(2,6,23,0.35)";
      ctx.beginPath();
      ctx.ellipse(1.5, 1.5, 7, 12, 0, 0, TAU);
      ctx.fill();
      ctx.fillStyle = worker ? "#f97316" : "#f1f5f9";
      ctx.beginPath();
      ctx.ellipse(swing, 11, 3.2, 4.5, 0, 0, TAU);
      ctx.ellipse(-swing, -11, 3.2, 4.5, 0, 0, TAU);
      ctx.fill();
      ctx.fillStyle = worker ? "#ea580c" : "#1e293b";
      ctx.strokeStyle = worker ? "#7c2d12" : "#020617";
      ctx.lineWidth = 0.8;
      ctx.beginPath();
      ctx.ellipse(0, 0, 6.5, 12, 0, 0, TAU);
      ctx.fill();
      ctx.stroke();
      if (worker) {
        ctx.strokeStyle = "#fde68a";
        ctx.lineWidth = 1.6;
        ctx.beginPath();
        ctx.moveTo(-1.5, -9);
        ctx.lineTo(-1.5, 9);
        ctx.moveTo(2.5, -9);
        ctx.lineTo(2.5, 9);
        ctx.stroke();
      } else {
        ctx.fillStyle = "#f8fafc";
        ctx.fillRect(-1, -4.5, 6, 9);
      }
      ctx.fillStyle = worker ? "#facc15" : "#78350f";
      ctx.beginPath();
      ctx.arc(0.5, 0, worker ? 5.6 : 5, 0, TAU);
      ctx.fill();
      ctx.fillStyle = "#f2c9a0";
      ctx.beginPath();
      ctx.arc(2.8, 0, worker ? 2.2 : 3, 0, TAU);
      ctx.fill();
      ctx.restore();
      text(actor.name, px, py + (actor.radius + 8) * L.scale, Math.max(7, 8 * L.scale), "rgba(244,114,182,0.85)", "center", 600);
    }

    /* ----- robot ----- */
    function robot(pose, o) {
      const k = L.scale * 1.45;
      ctx.save();
      ctx.translate(sx(pose.x), sy(pose.y));
      ctx.rotate(-pose.theta);
      ctx.scale(k, k);
      ctx.fillStyle = "rgba(2,6,23,0.4)";
      ctx.beginPath();
      ctx.arc(1.5, 1.5, 15, 0, TAU);
      ctx.fill();
      // wheels with moving tread
      [[10.5, wheel.l], [-10.5, wheel.r]].forEach((w) => {
        ctx.fillStyle = "#0f172a";
        ctx.fillRect(-7, w[0] - 2.2, 14, 4.4);
        ctx.strokeStyle = "#475569";
        ctx.lineWidth = 0.9;
        const off = ((w[1] % 4) + 4) % 4;
        for (let x = -7 + off; x < 7; x += 4) {
          ctx.beginPath();
          ctx.moveTo(x, w[0] - 2.2);
          ctx.lineTo(x, w[0] + 2.2);
          ctx.stroke();
        }
      });
      // rear caster
      ctx.fillStyle = "#64748b";
      ctx.beginPath();
      ctx.arc(-13, 0, 2.6, 0, TAU);
      ctx.fill();
      // chassis
      box({ x: -13, y: -8.5, w: 26, h: 17 }, "#e2e8f0", "#475569", 4, 1);
      // status LED bar on the front edge
      ctx.fillStyle = o.led;
      ctx.shadowColor = o.led;
      ctx.shadowBlur = 6;
      ctx.fillRect(12, -5, 2, 10);
      ctx.shadowBlur = 0;
      // ultrasonic pair
      [-6, 6].forEach((y) => {
        ctx.fillStyle = "#0f172a";
        ctx.beginPath();
        ctx.arc(13.5, y, 3, 0, TAU);
        ctx.fill();
        ctx.fillStyle = "#38bdf8";
        ctx.beginPath();
        ctx.arc(14.2, y, 1.4, 0, TAU);
        ctx.fill();
      });
      // camera
      box({ x: 6, y: -2.6, w: 6, h: 5.2 }, "#0f172a", "#38bdf8", 1.2, 0.8);
      ctx.fillStyle = "#38bdf8";
      ctx.beginPath();
      ctx.arc(11.2, 0, 1.6, 0, TAU);
      ctx.fill();
      // tray
      box({ x: -12, y: -9.8, w: 18, h: 19.6 }, "#94a3b8", "#334155", 3.5, 1);
      box({ x: -10.6, y: -8.4, w: 15.2, h: 16.8 }, "#cbd5e1", "#64748b", 2.5, 0.7);
      if (o.tray.cargo) cargo(o.cargoKind, o.tray, o.time);
      ctx.restore();
    }

    function cargo(kind, tray, time) {
      const pulse = tray.state === "loading" ? 1 + Math.sin(time * 6) * 0.08 : 1;
      const level = tray.state === "unloading" ? 0.25 + 0.75 * tray.level : 1;
      ctx.save();
      ctx.translate(-3, 0);
      ctx.scale(pulse * (0.78 + 0.22 * level), pulse * (0.78 + 0.22 * level));
      ctx.globalAlpha = level;
      if (kind === "dish") {
        ctx.fillStyle = "rgba(2,6,23,0.25)";
        ctx.beginPath();
        ctx.arc(0.8, 0.8, 6.6, 0, TAU);
        ctx.fill();
        ctx.fillStyle = "#ffffff";
        ctx.strokeStyle = "#94a3b8";
        ctx.lineWidth = 0.6;
        ctx.beginPath();
        ctx.arc(0, 0, 6.6, 0, TAU);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = "#f59e0b";
        ctx.beginPath();
        ctx.arc(-1, 0.5, 2.8, 0, TAU);
        ctx.fill();
        ctx.fillStyle = "#16a34a";
        ctx.beginPath();
        ctx.arc(1.8, -1.5, 1.5, 0, TAU);
        ctx.fill();
        ctx.fillStyle = "#dc2626";
        ctx.beginPath();
        ctx.arc(1.8, 2.2, 1.1, 0, TAU);
        ctx.fill();
      } else {
        ctx.fillStyle = "rgba(2,6,23,0.25)";
        ctx.fillRect(-5.2, -4.2, 12, 11);
        box({ x: -6, y: -5, w: 12, h: 10 }, "#c2410c", "#7c2d12", 1, 0.8);
        ctx.strokeStyle = "#fed7aa";
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.moveTo(-6, 0);
        ctx.lineTo(6, 0);
        ctx.stroke();
        ctx.fillStyle = "#fef3c7";
        ctx.fillRect(-2, -3.6, 4, 2.2);
      }
      ctx.restore();
    }

    /* ----- sensing overlays ----- */
    function cone(pose, scene, scenario, t, cfg) {
      const sectors = View().coneSectors(pose, scene, cfg);
      const range = 120 * L.scale;
      const cx = sx(pose.x);
      const cy = sy(pose.y);
      sectors.forEach((sector) => {
        ctx.beginPath();
        ctx.moveTo(cx, cy);
        ctx.arc(cx, cy, range, -sector.a1, -sector.a0);
        ctx.closePath();
        ctx.fillStyle = sector.color.css;
        ctx.fill();
        const mid = (sector.a0 + sector.a1) / 2;
        text(sector.name + " " + Math.round(sector.score * 100), cx + Math.cos(mid) * range * 0.62, cy - Math.sin(mid) * range * 0.62, Math.max(8, 9 * L.scale), "rgba(248,250,252,0.85)", "center", 700);
      });
      ctx.strokeStyle = "rgba(226,232,240,0.45)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.lineTo(cx + Math.cos(sectors[0].a1) * range, cy - Math.sin(sectors[0].a1) * range);
      ctx.moveTo(cx, cy);
      ctx.lineTo(cx + Math.cos(sectors[2].a0) * range, cy - Math.sin(sectors[2].a0) * range);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(cx, cy, range, -sectors[0].a1, -sectors[2].a0, false);
      ctx.stroke();
      // zone rays stop where they hit something
      const fov = (Number(cfg.FOV_DEG) * Math.PI) / 180;
      [fov / 3, 0, -fov / 3].forEach((offset) => {
        const hit = World().cast(pose.x, pose.y, pose.theta + offset, scenario, t, 120);
        if (hit === null) return;
        const hx = cx + Math.cos(pose.theta + offset) * hit * L.scale;
        const hy = cy - Math.sin(pose.theta + offset) * hit * L.scale;
        ctx.beginPath();
        ctx.arc(hx, hy, 3, 0, TAU);
        ctx.fillStyle = "#fb7185";
        ctx.fill();
      });
    }

    function beam(pose, sensor, cfg) {
      const dist = sensor.d === null || sensor.d === undefined ? 150 : Number(sensor.d);
      const len = Math.min(dist, 500) * L.scale;
      const half = (5 * Math.PI) / 180;
      const cx = sx(pose.x + Math.cos(pose.theta) * 14);
      const cy = sy(pose.y + Math.sin(pose.theta) * 14);
      const ex = cx + Math.cos(pose.theta) * len;
      const ey = cy - Math.sin(pose.theta) * len;
      const grad = ctx.createLinearGradient(cx, cy, ex, ey);
      grad.addColorStop(0, "rgba(34,211,238,0.55)");
      grad.addColorStop(1, "rgba(34,211,238,0.06)");
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.lineTo(cx + Math.cos(pose.theta + half) * len, cy - Math.sin(pose.theta + half) * len);
      ctx.lineTo(cx + Math.cos(pose.theta - half) * len, cy - Math.sin(pose.theta - half) * len);
      ctx.closePath();
      ctx.fillStyle = grad;
      ctx.fill();
      if (sensor.d_status === "fault") {
        pill("sensor fault", cx + Math.cos(pose.theta) * 40 * L.scale, cy - Math.sin(pose.theta) * 40 * L.scale, "#ef4444", Math.max(9, 10 * L.scale));
        return;
      }
      if (sensor.d !== null && sensor.d !== undefined) {
        const near = Number(sensor.d) <= Number(cfg.STOP_CM);
        ctx.beginPath();
        ctx.arc(ex, ey, 4, 0, TAU);
        ctx.fillStyle = near ? "#ef4444" : "#22d3ee";
        ctx.fill();
        pill(Math.round(sensor.d) + " cm", ex, ey - 14, near ? "#ef4444" : "#22d3ee", Math.max(9, 10 * L.scale));
      }
    }

    function sightLines(pose, scene, targetId) {
      (scene.markers || []).forEach((m) => {
        if (Number(m.dist_cm) < 30) return;
        const world = (last && last.scenario.markers.find((item) => Number(item.id) === Number(m.id))) || null;
        if (!world) return;
        const isTarget = targetId !== null && targetId !== undefined && Number(m.id) === Number(targetId);
        const color = isTarget ? "#22c55e" : "#38bdf8";
        ctx.beginPath();
        ctx.moveTo(sx(pose.x), sy(pose.y));
        ctx.lineTo(sx(world.x), sy(world.y));
        ctx.setLineDash([5, 5]);
        ctx.strokeStyle = rgba(color, 0.7);
        ctx.lineWidth = 1.2;
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.beginPath();
        ctx.arc(sx(world.x), sy(world.y), 17 * L.scale + 5, 0, TAU);
        ctx.strokeStyle = color;
        ctx.lineWidth = 2;
        ctx.stroke();
        const bearing = Math.atan2(world.y - pose.y, world.x - pose.x) - pose.theta;
        let deg = (bearing * 180) / Math.PI;
        while (deg > 180) deg -= 360;
        while (deg < -180) deg += 360;
        if (isTarget) pill("locked  " + "id " + m.id + "  " + Math.round(m.dist_cm) + " cm  " + (deg >= 0 ? "L" : "R") + Math.abs(Math.round(deg)) + "\u00b0", sx(world.x), sy(world.y) - 30 * L.scale - 6, color, Math.max(8, 9 * L.scale));
      });
    }

    function targetRing(m, time, locked) {
      const radius = (24 + Math.sin(time * 4) * 4) * L.scale + 8;
      ctx.beginPath();
      ctx.arc(sx(m.x), sy(m.y), radius, 0, TAU);
      ctx.strokeStyle = locked ? "rgba(34,197,94,0.9)" : "rgba(245,158,11,0.9)";
      ctx.lineWidth = 2.5;
      ctx.stroke();
    }

    function sweep(pose, time) {
      const cx = sx(pose.x);
      const cy = sy(pose.y);
      const r = 46 * L.scale;
      const a = -pose.theta + time * 3.4;
      ctx.beginPath();
      ctx.arc(cx, cy, r, a - 0.9, a);
      ctx.strokeStyle = "rgba(245,158,11,0.85)";
      ctx.lineWidth = 3;
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(cx, cy, r, 0, TAU);
      ctx.strokeStyle = "rgba(245,158,11,0.25)";
      ctx.lineWidth = 1;
      ctx.stroke();
    }

    function trail(points, color, dashed, width) {
      if (!points || points.length < 2) return;
      ctx.beginPath();
      points.forEach((p, i) => {
        if (i === 0) ctx.moveTo(sx(p.x), sy(p.y));
        else ctx.lineTo(sx(p.x), sy(p.y));
      });
      ctx.strokeStyle = color;
      ctx.lineWidth = width;
      if (dashed) ctx.setLineDash([5, 5]);
      ctx.lineJoin = "round";
      ctx.stroke();
      ctx.setLineDash([]);
    }

    function ghost(pose) {
      ctx.save();
      ctx.translate(sx(pose.x), sy(pose.y));
      ctx.rotate(-pose.theta);
      ctx.scale(L.scale * 1.1, L.scale * 1.1);
      ctx.strokeStyle = "#fbbf24";
      ctx.lineWidth = 1.4;
      ctx.setLineDash([3, 2]);
      ctx.beginPath();
      ctx.moveTo(16, 0);
      ctx.lineTo(-12, 10);
      ctx.lineTo(-12, -10);
      ctx.closePath();
      ctx.stroke();
      ctx.restore();
    }

    function scaleBar() {
      const len = 100 * L.scale;
      const x = L.ox + 6;
      const y = L.oy + L.sh * L.scale + 16;
      ctx.strokeStyle = "rgba(226,232,240,0.7)";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(x, y);
      ctx.lineTo(x + len, y);
      ctx.moveTo(x, y - 4);
      ctx.lineTo(x, y + 4);
      ctx.moveTo(x + len, y - 4);
      ctx.lineTo(x + len, y + 4);
      ctx.stroke();
      text("100 cm", x + len + 6, y, 10, "rgba(226,232,240,0.7)", "left", 600);
    }

    /* ----- main ----- */
    function draw(frame) {
      const scenario = frame.scenario;
      if (!layout(scenario)) return;
      last = frame;
      const cfg = frame.cfg;
      ctx.setTransform(L.dpr, 0, 0, L.dpr, 0, 0);
      ctx.clearRect(0, 0, L.w, L.h);
      ctx.fillStyle = "#020617";
      ctx.fillRect(0, 0, L.w, L.h);
      if (!scenario) {
        text("Loading room\u2026", L.w / 2, L.h / 2, 14, "#94a3b8", "center", 600);
        return;
      }
      const t = frame.t;
      const time = frame.time;
      const dt = frame.dt || 0;
      wheel.l += frame.wheels.left * dt;
      wheel.r += frame.wheels.right * dt;

      (scenario.zones || []).forEach(floorZone);
      (scenario.zones || []).forEach(zoneLabel);
      (scenario.decor || []).filter((d) => FLOOR_DECOR[d.kind]).forEach(decorItem);
      (scenario.markers || []).forEach((m) => marker(m, { hover: Number(frame.hoverMarker) === Number(m.id) && frame.hoverMarker !== null }, cfg));

      (scenario.obstacles || []).forEach((o) => {
        if (o.kind === "rack") rack(o);
        else if (o.kind === "table") table(o);
        else if (o.kind === "door") door(o);
        else wallRect(o);
      });
      (scenario.decor || []).filter((d) => !FLOOR_DECOR[d.kind] && !TOP_DECOR[d.kind]).forEach(decorItem);
      (scenario.decor || []).filter((d) => TOP_DECOR[d.kind]).forEach(decorItem);
      (scenario.walls || []).forEach(wallRect);

      if (frame.showEstimate) {
        trail(frame.estimateTrail, "rgba(251,191,36,0.85)", true, 1.5);
        if (frame.estimate) ghost(frame.estimate);
      }
      trail(frame.trail, "rgba(34,211,238,0.6)", false, 2);

      const pose = frame.pose;
      if (pose) {
        if (frame.showSensors && frame.scene) {
          cone(pose, frame.scene, scenario, t, cfg);
          sightLines(pose, frame.scene, frame.targetId);
          beam(pose, frame.sensor || { d: null }, cfg);
        }
      }
      const targetMarker = frame.targetId === null || frame.targetId === undefined ? null : (scenario.markers || []).find((m) => Number(m.id) === Number(frame.targetId));
      if (targetMarker && frame.targetActive) {
        const locked = !!(frame.scene && (frame.scene.markers || []).some((m) => Number(m.id) === Number(frame.targetId)));
        targetRing(targetMarker, time, locked);
      }
      (scenario.actors || []).forEach((a) => person(a, t, scenario));
      if (pose) {
        if (frame.searching) sweep(pose, time);
        robot(pose, { led: TONE[frame.tone] || "#94a3b8", tray: frame.tray, cargoKind: (scenario.cargo && scenario.cargo.kind) || "crate", time });
        if (frame.pill) pill(frame.pill, sx(pose.x), sy(pose.y) - 34 * L.scale - 10, TONE[frame.tone] || "#94a3b8", Math.max(9, 10 * L.scale));
      }
      scaleBar();
      if (frame.estop) {
        ctx.strokeStyle = "rgba(239,68,68,0.9)";
        ctx.lineWidth = 5;
        ctx.strokeRect(2.5, 2.5, L.w - 5, L.h - 5);
        pill("E-STOP LATCHED", L.w / 2, 22, "#ef4444", 12);
      } else if (frame.manual) {
        pill("MANUAL", L.w / 2, 22, "#f59e0b", 12);
      }
    }

    function pickMarker(px, py) {
      if (!last || !last.scenario) return null;
      let best = null;
      let bestD = 28;
      (last.scenario.markers || []).forEach((m) => {
        const d = Math.hypot(sx(m.x) - px, sy(m.y) - py);
        if (d < bestD) {
          bestD = d;
          best = Number(m.id);
        }
      });
      return best;
    }

    function resetWheels() {
      wheel.l = 0;
      wheel.r = 0;
    }

    return { draw, pickMarker, resetWheels, layout: L };
  }

  /* The robot's own camera, drawn from the same scene packet the decision code reads. */
  function drawCamera(canvas, frame) {
    const ctx = canvas.getContext("2d");
    const dpr = root.devicePixelRatio || 1;
    const cw = canvas.clientWidth;
    const ch = canvas.clientHeight;
    if (!cw || !ch) return;
    if (canvas.width !== Math.round(cw * dpr) || canvas.height !== Math.round(ch * dpr)) {
      canvas.width = Math.round(cw * dpr);
      canvas.height = Math.round(ch * dpr);
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const horizon = ch * 0.46;
    const wall = ctx.createLinearGradient(0, 0, 0, horizon);
    wall.addColorStop(0, "#1e293b");
    wall.addColorStop(1, "#334155");
    ctx.fillStyle = wall;
    ctx.fillRect(0, 0, cw, horizon);
    const floor = ctx.createLinearGradient(0, horizon, 0, ch);
    floor.addColorStop(0, "#475569");
    floor.addColorStop(1, "#1e293b");
    ctx.fillStyle = floor;
    ctx.fillRect(0, horizon, cw, ch - horizon);
    ctx.strokeStyle = "rgba(148,163,184,0.18)";
    ctx.lineWidth = 1;
    for (let i = -6; i <= 6; i += 1) {
      ctx.beginPath();
      ctx.moveTo(cw / 2 + i * 8, horizon);
      ctx.lineTo(cw / 2 + i * cw * 0.28, ch);
      ctx.stroke();
    }
    const cfg = frame.cfg;
    const scene = frame.scene;
    const tol = Number(cfg.MARKER_CENTER_TOL);
    ctx.setLineDash([3, 4]);
    ctx.strokeStyle = "rgba(226,232,240,0.35)";
    [0.5 - tol, 0.5 + tol].forEach((c) => {
      ctx.beginPath();
      ctx.moveTo(cw * c, 0);
      ctx.lineTo(cw * c, ch);
      ctx.stroke();
    });
    ctx.setLineDash([]);
    if (scene && scene.zones) {
      ["L", "C", "R"].forEach((name, i) => {
        const score = Number(scene.zones[name] || 0);
        const colour = View().zoneColor(score);
        const barH = ch * (0.08 + 0.55 * score);
        ctx.fillStyle = colour.css;
        ctx.fillRect((cw / 3) * i + 2, ch - barH, cw / 3 - 4, barH);
        ctx.fillStyle = "rgba(248,250,252,0.9)";
        ctx.font = "700 10px system-ui, sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "alphabetic";
        ctx.fillText(name + " " + Math.round(score * 100) + "%", (cw / 3) * i + cw / 6, ch - 4);
      });
    }
    ((scene && scene.markers) || []).forEach((m) => {
      const size = Math.max(14, Math.min(ch * 0.8, (Number(m.w) || 20) * (cw / 320)));
      const x = Number(m.cx) * cw;
      const y = horizon + (ch - horizon) * 0.1;
      const isTarget = frame.targetId !== null && frame.targetId !== undefined && Number(m.id) === Number(frame.targetId);
      const colour = isTarget ? "#22c55e" : "#38bdf8";
      ctx.fillStyle = "#f8fafc";
      ctx.fillRect(x - size / 2, y - size / 2, size, size);
      const inner = size * 0.84;
      ctx.fillStyle = "#020617";
      ctx.fillRect(x - inner / 2, y - inner / 2, inner, inner);
      const cell = inner / 6;
      const bits = arucoBits(m.id);
      ctx.fillStyle = "#f8fafc";
      for (let i = 0; i < 16; i += 1) {
        if (bits[i]) ctx.fillRect(x - inner / 2 + cell * ((i % 4) + 1), y - inner / 2 + cell * (Math.floor(i / 4) + 1), cell, cell);
      }
      ctx.strokeStyle = colour;
      ctx.lineWidth = 2;
      ctx.strokeRect(x - size / 2 - 3, y - size / 2 - 3, size + 6, size + 6);
      ctx.fillStyle = colour;
      ctx.font = "700 10px system-ui, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "alphabetic";
      ctx.fillText("id " + m.id + " \u00b7 " + Math.round(m.dist_cm) + " cm", x, y - size / 2 - 8);
    });
    ctx.font = "700 10px system-ui, sans-serif";
    ctx.textBaseline = "top";
    ctx.textAlign = "left";
    ctx.fillStyle = "rgba(248,250,252,0.85)";
    ctx.fillText("ROBOT CAMERA", 8, 6);
    ctx.textAlign = "right";
    const sensor = frame.sensor || {};
    ctx.fillStyle = sensor.d_status === "fault" ? "#f87171" : "rgba(248,250,252,0.85)";
    ctx.fillText(sensor.d === null || sensor.d === undefined ? (sensor.d_status === "fault" ? "ultrasonic fault" : "no echo") : "echo " + Math.round(sensor.d) + " cm", cw - 8, 6);
    if (!(scene && (scene.markers || []).length)) {
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillStyle = "rgba(226,232,240,0.7)";
      ctx.font = "600 11px system-ui, sans-serif";
      ctx.fillText("no marker in view", cw / 2, horizon);
    }
  }

  root.RobotSimRender = { create, drawCamera };
})(typeof globalThis !== "undefined" ? globalThis : this);
