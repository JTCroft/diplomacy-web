"""The real server, over HTTP."""

import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

from diplomacy_web import backups, db, offsite, play
from diplomacy_web.app import create_app

START_SECONDS = 20


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.delenv(offsite.BUCKET_VARIABLE, raising=False)
    path = tmp_path / "game.db"
    conn = db.create(path)
    token = play.create_game(conn, "http://localhost")
    for number in range(7):
        play.join(conn, f"Player {chr(65 + number)}", "1234")
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    output = tmp_path / "output.txt"
    process = subprocess.Popen(
        [sys.executable, "-c", "import diplomacy_web; diplomacy_web.main()",
         "--db", str(path), "serve", "--port", str(port)],
        stdout=output.open("w"), stderr=subprocess.STDOUT)
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(START_SECONDS * 10):
            try:
                urllib.request.urlopen(url, timeout=2).close()
                break
            except urllib.error.HTTPError:
                pytest.fail(output.read_text())
            except OSError:
                time.sleep(0.1)
        yield path, url, token, process, output
    finally:
        process.kill()
        process.wait()


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args):
        return None


def _sign_in_cookie(base, **headers):
    form = urllib.parse.urlencode({"name": "Player A", "pin": "1234"}).encode()
    request = urllib.request.Request(f"{base}/sign-in", form, headers)
    with pytest.raises(urllib.error.HTTPError) as redirect:
        urllib.request.build_opener(_Stay).open(request, timeout=10)
    assert redirect.value.code == 302
    return redirect.value.headers["Set-Cookie"]


def test_serving(server):
    path, base, token, process, output = server
    assert "Secure" not in _sign_in_cookie(base)
    assert "Secure" in _sign_in_cookie(base, **{"X-Forwarded-Proto": "https"})
    for _ in range(50):
        if backups.list_backups(path):
            break
        time.sleep(0.1)
    assert len(backups.list_backups(path)) == 1, "the schedule runs, once"
    process.send_signal(signal.SIGTERM)
    assert process.wait(timeout=15) == 0
    assert f"join/{token}" not in output.read_text(), "the private link stays out of the logs"


def test_opening_from_a_phones_home_screen(tmp_path):
    db.create(tmp_path / "game.db").close()
    client = create_app(tmp_path / "game.db").test_client()
    assert 'rel="manifest" href="/static/manifest.json"' in client.get("/").text
    manifest = client.get("/static/manifest.json")
    assert manifest.mimetype == "application/json"
    assert manifest.json["display"] == "standalone"
    for icon in manifest.json["icons"]:
        assert client.get(f"/static/{icon['src']}").mimetype == icon["type"]
