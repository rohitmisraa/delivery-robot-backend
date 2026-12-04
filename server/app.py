"""Flask application factory."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import click
from flask import Flask, request
from flask_sock import Sock
from spectree import SpecTree

from server.api.http import APIError, fail
from server.api.pages import pages
from server.api.routes import bp
from server.api.ws import register as register_ws
from server.auth.passwords import hash_password
from server.auth.tokens import new_token, token_hash
from server.config import shared_dict
from server.core.bus import EventBus
from server.core.clock import Clock
from server.core.state import RobotState
from server.services import cycle
from server.services.alerts import Alerts
from server.services.metrics import Metrics
from server.settings import load_settings
from server.storage.cyclelog import CycleLogger
from server.storage.db import connect, seed_markers
from server.storage.repos import audit, create_user, insert_device, user_by_name
from server.auth.ratelimit import Limiter

ROOT = Path(__file__).resolve().parents[1]


def create_app(overrides: dict | None = None) -> Flask:
    settings = load_settings(overrides)
    app = Flask(
        __name__,
        template_folder=str(ROOT / "dashboard" / "templates"),
        static_folder=str(ROOT / "dashboard" / "static"),
        static_url_path="/static",
    )
    app.config["SECRET_KEY"] = settings.jwt_secret
    app.config["MAX_CONTENT_LENGTH"] = settings.max_frame_bytes + 4096
    clock = Clock()
    state = RobotState()
    state.started_ms = clock.now_ms()
    conn, lock = connect(settings.db_path)
    app.extensions["settings"] = settings
    app.extensions["clock"] = clock
    app.extensions["state"] = state
    app.extensions["bus"] = EventBus(settings.max_ws_clients)
    app.extensions["db"] = (conn, lock)
    app.extensions["limiter"] = Limiter()
    app.extensions["metrics"] = Metrics()
    app.extensions["alerts"] = Alerts(settings.alert_webhook_url)
    app.extensions["cycles"] = CycleLogger(settings.log_dir)
    app.extensions["stop"] = threading.Event()
    if settings.seed_markers:
        seed_markers(conn, lock, clock.now_ms())
    if settings.seed_admin_user and settings.seed_admin_password:
        with lock:
            if user_by_name(conn, settings.seed_admin_user) is None:
                create_user(
                    conn,
                    settings.seed_admin_user,
                    hash_password(settings.seed_admin_password),
                    "admin",
                    clock.now_ms(),
                )
    cycle.install_vision_callback(app.extensions)
    state.vision_degraded = True
    if settings.vision_enabled:
        from server.vision.detector import load_detector
        from server.vision.worker import VisionWorker

        detector = load_detector(settings.model_path, float(shared_dict()["YOLO_CONF"]), int(shared_dict()["YOLO_IMGSZ"]))
        state.vision_degraded = getattr(detector, "name", "none") != "yolov8n"
        worker = VisionWorker(detector, shared_dict(), app.extensions["vision_callback"])
        app.extensions["vision"] = worker
        if settings.start_threads:
            worker.start()
    app.register_blueprint(bp)
    app.register_blueprint(pages)
    register_ws(Sock(app))
    spec = SpecTree("flask", title="Robot API", version="1.0.0", path="api/docs")
    spec.register(app)

    @app.errorhandler(APIError)
    def on_api_error(err: APIError):
        return fail(err.code, err.message, err.status, err.details)

    @app.errorhandler(404)
    def on_404(err):
        if request.path.startswith("/api") or request.path in {"/sensor", "/frame"}:
            return fail("NOT_FOUND", "not found", 404)
        return err

    @app.after_request
    def headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data: blob:; connect-src 'self'; "
            "style-src 'self'; script-src 'self'; base-uri 'none'; form-action 'self'"
        )
        response.headers["X-Server-Time"] = str(clock.now_ms())
        return response

    if settings.start_threads:
        thread = threading.Thread(target=_housekeeping, args=(app,), name="housekeeping", daemon=True)
        thread.start()
        app.extensions["house_thread"] = thread

    @app.cli.command("create-admin")
    @click.option("--username", required=True)
    @click.option("--password", required=True)
    def create_admin(username: str, password: str) -> None:
        database, db_lock = app.extensions["db"]
        with db_lock:
            if user_by_name(database, username):
                click.echo("user already exists")
                return
            create_user(database, username, hash_password(password), "admin", app.extensions["clock"].now_ms())
        click.echo(f"created {username}")

    @app.cli.command("create-device")
    @click.option("--name", required=True)
    @click.option("--role", type=click.Choice(["motor", "cam"]), required=True)
    @click.option("--kind", type=click.Choice(["real", "sim"]), default="real", show_default=True)
    def create_device(name: str, role: str, kind: str) -> None:
        """Provision a device and print its token once (for firmware secrets.h)."""
        database, db_lock = app.extensions["db"]
        raw = new_token()
        now = app.extensions["clock"].now_ms()
        with db_lock:
            device_id = insert_device(database, name, role, kind, token_hash(raw), now)
            audit(database, now, "cli", "provision", str(device_id))
        click.echo(f"id={device_id} role={role} kind={kind}")
        click.echo(raw)

    return app


def _housekeeping(app: Flask) -> None:
    stop = app.extensions["stop"]
    while not stop.wait(1.0):
        try:
            with app.app_context():
                cycle.housekeeping_tick()
        except Exception:
            time.sleep(0.2)
