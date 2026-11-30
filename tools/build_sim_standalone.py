"""One HTML file that runs the sim from disk, with no server.

It renders the same `sim.html` template the dashboard serves, then inlines the
stylesheet, scripts and scenario files, and drops the server-only navigation.
"""

from __future__ import annotations

import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

OUT = ROOT / "dashboard" / "static" / "sim_standalone.html"
STATIC = ROOT / "dashboard" / "static"
SERVER_ONLY = ("alpine-app.js", "alpine-csp.min.js", "htmx.min.js", "robotclient.js")


def render_page() -> str:
    from server.app import create_app

    with tempfile.TemporaryDirectory() as tmp:
        app = create_app(
            {
                "db_path": str(Path(tmp) / "build.db"),
                "log_dir": str(Path(tmp) / "logs"),
                "auth_required": False,
                "start_threads": False,
                "vision_enabled": False,
            }
        )
        with app.test_client() as client:
            response = client.get("/sim")
            html = response.get_data(as_text=True)
        conn, _lock = app.extensions["db"]
        conn.close()
    if response.status_code != 200:
        raise SystemExit(f"cannot render /sim: {response.status_code}")
    return html


def inline_script(match: re.Match[str]) -> str:
    src = match.group(1)
    name = src.split("?")[0].rsplit("/static/", 1)[-1]
    if name.endswith(SERVER_ONLY):
        return ""
    body = (STATIC / name).read_text(encoding="utf-8").replace("</script>", "<\\/script>")
    return "<script>\n" + body + "\n</script>"


def standalone_shell() -> str:
    """A small stand-in for the RobotClient parts the sim page uses."""
    return """<script>
(function () {
  const toast = (message) => {
    const box = document.getElementById("toasts");
    if (!box) return;
    const item = document.createElement("div");
    item.className = "pointer-events-auto rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-100";
    item.textContent = message;
    box.append(item);
    setTimeout(() => item.remove(), 4000);
  };
  const hooks = { estop: null };
  const estop = () => { if (hooks.estop) hooks.estop(); };
  globalThis.RobotClient = { toast, estop, hooks, api: async () => { throw new Error("offline"); }, clock: () => {} };
  document.addEventListener("DOMContentLoaded", () => {
    const button = document.getElementById("global-estop");
    if (button) button.addEventListener("click", estop);
    const tick = () => document.querySelectorAll("[data-clock]").forEach((n) => { n.textContent = new Date().toLocaleTimeString(); });
    tick();
    setInterval(tick, 1000);
  });
  document.addEventListener("keydown", (event) => {
    const typing = event.target && /INPUT|TEXTAREA|SELECT/.test(event.target.tagName);
    if (event.key === "Escape" || (event.code === "Space" && !typing)) {
      event.preventDefault();
      estop();
    }
  });
})();
</script>"""


def main() -> None:
    scenarios = {}
    for path in sorted((ROOT / "sim" / "scenarios").glob("*.json")):
        scenarios[path.stem] = json.loads(path.read_text(encoding="utf-8"))

    html = render_page()
    css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
    html = re.sub(r'<link rel="stylesheet" href="[^"]*uPlot[^"]*">\s*', "", html)
    html = re.sub(r'<link rel="stylesheet" href="[^"]*app\.css[^"]*">', lambda _m: "<style>\n" + css + "\n</style>", html)
    html = re.sub(r'<div class="bg-red-700[^>]*>AUTH DISABLED[^<]*</div>\s*', "", html)
    html = re.sub(r'<button id="nav-toggle".*?</button>\s*', "", html, flags=re.S)
    html = re.sub(r'<div id="nav-drawer".*?</nav>\s*</div>\s*', "", html, flags=re.S)
    html = re.sub(r'<aside class="sticky.*?</aside>\s*', "", html, flags=re.S)
    html = re.sub(r"<details[^>]*>\s*<summary[^>]*>Send to a real server.*?</details>\s*", "", html, flags=re.S)
    html = html.replace("Robot control room", "Robot simulator (offline)")
    scenario_tag = "<script>globalThis.SIM_SCENARIOS = " + json.dumps(scenarios).replace("</", "<\\/") + ";</script>"
    html = re.sub(r'<script src="([^"]+)"[^>]*></script>', inline_script, html)
    html = html.replace("</head>", standalone_shell() + "\n" + scenario_tag + "\n</head>", 1)
    # Page scripts run at the end of <body>; the stand-in above must be defined first, and is.
    OUT.write_text(html, encoding="utf-8")
    print(OUT)


if __name__ == "__main__":
    main()
