"""HTML pages. The dashboard is a client of the same API."""

from __future__ import annotations

from pathlib import Path

from flask import Blueprint, current_app, redirect, render_template, request, send_from_directory, url_for

from server.api.routes import current_actor
from server.config import CONFIG_HASH

pages = Blueprint("pages", __name__)

NAV = [
    ("live", "Live", "pages.live_page"),
    ("drive", "Drive", "pages.drive_page"),
    ("sim", "Simulate", "pages.sim_page"),
    ("missions", "Missions", "pages.missions_page"),
    ("trials", "Trials", "pages.trials_page"),
    ("vision", "Vision", "pages.vision_page"),
    ("logs", "Logs", "pages.logs_page"),
    ("devices", "Devices", "pages.devices_page"),
    ("settings", "Settings", "pages.settings_page"),
]


TITLES = {
    "live": "Live",
    "drive": "Drive",
    "sim": "Simulator",
    "missions": "Missions",
    "trials": "Trials and evidence",
    "vision": "Vision lab",
    "logs": "Logs and incidents",
    "devices": "Devices",
    "settings": "Settings",
    "login": "Sign in",
}


def _guard():
    settings = current_app.extensions["settings"]
    actor = current_actor()
    if settings.auth_on() and (actor is None or actor["auth"] == "lan"):
        return redirect(url_for("pages.login_page", next=request.path))
    return None


def _render(page: str, **extra):
    blocked = _guard()
    if blocked is not None and page != "login":
        return blocked
    settings = current_app.extensions["settings"]
    return render_template(
        f"{page}.html",
        page=page,
        page_title=TITLES.get(page, page.title()),
        nav=NAV,
        auth_on=settings.auth_on(),
        server_mode=settings.server_mode,
        config_hash=CONFIG_HASH,
        actor=current_actor(),
        **extra,
    )


@pages.get("/")
def live_page():
    return _render("live")


@pages.get("/drive")
def drive_page():
    return _render("drive")


@pages.get("/sim")
def sim_page():
    return _render("sim")


@pages.get("/missions")
def missions_page():
    return _render("missions")


@pages.get("/trials")
def trials_page():
    return _render("trials")


@pages.get("/vision")
def vision_page():
    return _render("vision")


@pages.get("/logs")
def logs_page():
    return _render("logs")


@pages.get("/devices")
def devices_page():
    return _render("devices")


@pages.get("/settings")
def settings_page():
    return _render("settings")


@pages.get("/login")
def login_page():
    return _render("login")


@pages.get("/partials/markers")
def markers_partial():
    blocked = _guard()
    if blocked is not None:
        return blocked
    conn, lock = current_app.extensions["db"]
    with lock:
        from server.storage import repos

        rows = repos.list_markers(conn)
    return render_template("partials/markers.html", markers=rows)


@pages.get("/sim/scenarios/<name>.json")
def scenario_file(name: str):
    blocked = _guard()
    if blocked is not None:
        return blocked
    if name not in {"factory", "restaurant"}:
        return ("not found", 404)
    folder = Path(__file__).resolve().parents[2] / "sim" / "scenarios"
    return send_from_directory(folder, f"{name}.json")
