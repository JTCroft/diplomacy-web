"""Builds the Flask application."""

from datetime import datetime

from flask import Flask, g, request

from . import backdrop, db, entry, invites, pages, setups, solo_entry

MAX_REQUEST_BYTES = 64 * 1024
# The AGPL licence means offering the source to everyone who uses the site.
SOURCE_URL = "https://github.com/JTCroft/diplomacy-web"
PAGE_POLICY = "default-src 'self'; frame-ancestors 'none'; form-action 'self'"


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
    app.jinja_env.globals |= {"source_url": SOURCE_URL, "backdrop": backdrop}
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
