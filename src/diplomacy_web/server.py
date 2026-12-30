"""Serves the site with gunicorn."""

from gunicorn.app.base import BaseApplication

from .app import create_app

# One process, so background work only runs once. Threads handle the visitors.
WORKERS = 1
THREADS = 8


class Server(BaseApplication):
    def __init__(self, db_path, host, port, on_start, bot_names=()):
        """`on_start` runs in the serving process, to start background work."""
        self.db_path = db_path
        self.bind = f"{host}:{port}"
        self.on_start = on_start
        self.bot_names = bot_names
        super().__init__()

    def load_config(self):
        # HTTPS is recognised from X-Forwarded-Proto, but only when sent by a
        # proxy on this machine. Requests aren't logged: their addresses hold
        # the private link.
        settings = {
            "bind": self.bind,
            "workers": WORKERS,
            "threads": THREADS,
            "worker_class": "gthread",
            "forwarded_allow_ips": "127.0.0.1,::1",
            "accesslog": None,
            "control_socket_disable": True,
            "proc_name": "diplomacy-web",
            "post_worker_init": lambda _worker: self.on_start(),
        }
        for name, value in settings.items():
            self.cfg.set(name, value)

    def load(self):
        return create_app(self.db_path, self.bot_names)
