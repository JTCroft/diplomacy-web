"""Builds the Flask application."""

import io
import zipfile
from datetime import datetime
from pathlib import Path

from flask import Flask, g, request, send_file

from . import db, entry, invites, pages, setups, solo_entry

MAX_REQUEST_BYTES = 64 * 1024
SOURCE_SUFFIXES = {".py", ".html", ".css", ".js", ".svg", ".png"}
PAGE_POLICY = "default-src 'self'; frame-ancestors 'none'; form-action 'self'"


def _source_zip():
    """This app's own source, which its AGPL licence obliges us to offer."""
    root = Path(__file__).parent
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(root.rglob("*")):
            if path.suffix in SOURCE_SUFFIXES:
                archive.write(path, Path("diplomacy_web") / path.relative_to(root))
    buffer.seek(0)
    return send_file(buffer, download_name="diplomacy-web-source.zip", as_attachment=True)


def create_app(db_path=None, bot_names=()):
    """`bot_names` are players to keep when a finished game is followed by another."""
    app = Flask(__name__)
    app.config["DB_PATH"] = db_path or db.default_path()
    app.config["BOT_NAMES"] = bot_names
    app.config["MAX_CONTENT_LENGTH"] = MAX_REQUEST_BYTES
    app.extensions["guesses"] = invites.Guesses()
    app.register_blueprint(entry.bp)
    app.register_blueprint(solo_entry.bp)
    app.register_blueprint(pages.bp)
    app.register_blueprint(pages.bp, name=pages.PRACTICE, url_prefix="/practice")
    app.add_url_rule("/source.zip", "source", _source_zip)
    app.add_template_filter(lambda at: datetime.fromtimestamp(at).strftime("%-d %b, %H:%M"),
                            "when")
    app.add_template_filter(setups.names, "countries")

    @app.errorhandler(404)
    def not_found(_error):
        return entry.message("Page not found", "Check the link the host sent you."), 404

    @app.after_request
    def headers(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        response.headers.setdefault("Content-Security-Policy", PAGE_POLICY)
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Robots-Tag"] = "noindex"
        return response

    @app.teardown_appcontext
    def close(_error):
        conn = g.pop("conn", None)
        if conn is not None:
            conn.close()

    return app
