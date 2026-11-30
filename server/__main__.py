"""Dev server. LAN mode refuses a non-loopback bind while auth is off."""

from server.app import create_app
from server.settings import assert_bind_safe, load_settings


def main() -> None:
    settings = load_settings()
    assert_bind_safe(settings)
    app = create_app()
    app.run(host=settings.bind_host, port=settings.bind_port, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
