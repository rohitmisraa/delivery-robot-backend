import pytest

from server.app import create_app
from server.auth.passwords import hash_password
from server.auth.tokens import new_token, token_hash
from server.storage import repos


@pytest.fixture
def app(tmp_path):
    application = create_app(
        {
            "db_path": str(tmp_path / "robot.db"),
            "log_dir": str(tmp_path / "logs"),
            "auth_required": True,
            "start_threads": False,
            "vision_enabled": False,
            "seed_markers": True,
            "jwt_secret": "test-secret",
            "server_mode": "lan",
        }
    )
    conn, lock = application.extensions["db"]
    with lock:
        repos.create_user(conn, "admin", hash_password("secret"), "admin", 1)
    yield application
    application.extensions["cycles"].close()


@pytest.fixture
def client(app):
    return app.test_client()


def login(client) -> str:
    response = client.post("/api/v1/auth/login", json={"username": "admin", "password": "secret"})
    assert response.status_code == 200, response.get_json()
    cookie = client.get_cookie("csrf_token")
    assert cookie is not None
    return cookie.value


def auth_headers(csrf: str) -> dict[str, str]:
    return {"X-CSRF-Token": csrf}


def provision(app, role: str = "motor", kind: str = "real", name: str | None = None) -> str:
    raw = new_token()
    conn, lock = app.extensions["db"]
    with lock:
        repos.insert_device(conn, name or role, role, kind, token_hash(raw), 1)
    return raw
