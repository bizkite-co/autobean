import json
import sys
import threading
from http.client import HTTPConnection
from urllib import request as urlrequest

from src.bank.link_server import run_plaid_link_server


def test_link_server_prints_the_url_before_the_browser(monkeypatch) -> None:
    lines: list[str] = []

    class _Out:
        def write(self, text: str) -> int:
            lines.append(text)
            return len(text)

        def flush(self) -> None:
            return None

    monkeypatch.setattr(sys, "__stdout__", _Out())
    monkeypatch.setattr("src.bank.link_server.webbrowser.open", lambda url: False)
    result = run_plaid_link_server("link-sandbox-test", port=4411, timeout_seconds=0, open_browser=True)
    shown = "".join(lines)
    assert result is None
    assert "Plaid Link: http://127.0.0.1:4411" in shown
    assert "The browser did not open" in shown


def _post(port: int, path: str, payload: dict[str, object]) -> None:
    body = json.dumps(payload).encode()
    req = urlrequest.Request(
        f"http://127.0.0.1:{port}{path}",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlrequest.urlopen(req, timeout=2) as response:
        assert response.status == 200


def test_exit_does_not_drop_the_success_callback() -> None:
    port = 4391
    holder: dict[str, object] = {}

    def run() -> None:
        holder["result"] = run_plaid_link_server(
            "link-sandbox-test",
            port=port,
            timeout_seconds=5,
            open_browser=False,
        )

    thread = threading.Thread(target=run)
    thread.start()
    _wait_until_listening(port)
    _post(port, "/exit", {"error": None})
    _post(
        port,
        "/callback",
        {
            "public_token": "public-sandbox-token",
            "metadata": {"institution": {"name": "First Platypus Bank"}},
        },
    )
    thread.join(timeout=5)

    assert holder["result"] == ("public-sandbox-token", {"institution": {"name": "First Platypus Bank"}})


def test_closing_link_without_a_bank_returns_nothing() -> None:
    port = 4392
    holder: dict[str, object] = {}

    def run() -> None:
        holder["result"] = run_plaid_link_server(
            "link-sandbox-test",
            port=port,
            timeout_seconds=5,
            open_browser=False,
        )

    thread = threading.Thread(target=run)
    thread.start()
    _wait_until_listening(port)
    _post(port, "/exit", {"error": None})
    thread.join(timeout=5)

    assert holder["result"] is None


def _wait_until_listening(port: int) -> None:
    for _ in range(50):
        connection = HTTPConnection("127.0.0.1", port, timeout=0.2)
        try:
            connection.request("GET", "/")
            response = connection.getresponse()
            response.read()
            return
        except OSError:
            continue
        finally:
            connection.close()
    raise AssertionError(f"link server did not listen on {port}")
