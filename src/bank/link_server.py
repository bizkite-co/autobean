"""Local HTTP server to host Plaid Link and capture the public_token callback."""

from __future__ import annotations

import json
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

LINK_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Autobean - Connect Bank Account</title>
  <script src="https://cdn.plaid.com/link/v2/stable/link-initialize.js"></script>
  <style>
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #0f172a;
      color: #f8fafc;
      display: flex;
      align-items: center;
      justify-content: center;
      height: 100vh;
      margin: 0;
    }
    .card {
      background: #1e293b;
      padding: 2.5rem;
      border-radius: 1rem;
      max-width: 480px;
      text-align: center;
      box-shadow: 0 20px 25px -5px rgba(0, 0, 0, 0.5);
      border: 1px solid #334155;
    }
    h1 {
      font-size: 1.5rem;
      margin-top: 0;
      margin-bottom: 0.75rem;
      color: #38bdf8;
    }
    p {
      color: #94a3b8;
      line-height: 1.5;
      font-size: 0.95rem;
    }
    .spinner {
      margin: 1.5rem auto;
      width: 40px;
      height: 40px;
      border: 4px solid #334155;
      border-top-color: #38bdf8;
      border-radius: 50%;
      animation: spin 1s linear infinite;
    }
    @keyframes spin {
      to { transform: rotate(360deg); }
    }
    .success {
      color: #4ade80;
      font-weight: 600;
      font-size: 1.1rem;
    }
    .error {
      color: #f87171;
      font-weight: 600;
    }
  </style>
</head>
<body>
  <div class="card">
    <h1>Autobean Bank Connection</h1>
    <div id="spinner" class="spinner"></div>
    <p id="msg">Opening Plaid Link securely... Please complete authentication in the popup window.</p>
  </div>

  <script>
    let handedOff = false;
    const linkHandler = Plaid.create({
      token: '__LINK_TOKEN__',
      onSuccess: async (public_token, metadata) => {
        handedOff = true;
        document.getElementById('msg').innerHTML = 'Sending the connection to the terminal...';
        const institution = metadata && metadata.institution ? metadata.institution : null;
        const accounts = metadata && metadata.accounts ? metadata.accounts : [];
        try {
          const response = await fetch('/callback', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ public_token, metadata: { institution, accounts } })
          });
          document.getElementById('spinner').style.display = 'none';
          if (!response.ok) {
            throw new Error('callback failed');
          }
          document.getElementById('msg').innerHTML = '<span class="success">Bank connected successfully!</span><br><br>You can now close this tab and return to your terminal.';
        } catch (e) {
          document.getElementById('spinner').style.display = 'none';
          document.getElementById('msg').innerHTML = '<span class="error">The terminal did not receive this connection.</span><br>Run <code>ab plaid connect</code> again.';
        }
      },
      onExit: async (err, metadata) => {
        if (handedOff) {
          return;
        }
        document.getElementById('spinner').style.display = 'none';
        if (err) {
          document.getElementById('msg').innerHTML = '<span class="error">Connection failed:</span><br>' + (err.display_message || err.error_message);
        } else {
          document.getElementById('msg').innerHTML = '<span style="color:#94a3b8;">Link window closed.</span><br>You may close this tab.';
        }
        try {
          await fetch('/exit', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ error: err ? { error_code: err.error_code, error_message: err.error_message } : null })
          });
        } catch (e) {}
      }
    });

    // Auto-open Link popup
    linkHandler.open();
  </script>
</body>
</html>
"""


class _LinkCallbackHandler(BaseHTTPRequestHandler):
    link_token: str = ""
    result: dict[str, Any] | None = None
    done_event: threading.Event

    def log_message(self, format: str, *args: Any) -> None:
        # Suppress standard logging to keep terminal output clean
        pass

    def do_GET(self) -> None:
        if self.path in ("/", "/index.html"):
            html = LINK_HTML_TEMPLATE.replace("__LINK_TOKEN__", self.link_token)
            content = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self) -> None:
        content_len = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_len).decode("utf-8") if content_len > 0 else "{}"
        try:
            payload = json.loads(body)
        except Exception:
            payload = {}

        if self.path == "/callback":
            self.__class__.result = payload
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')
            self.done_event.set()
        elif self.path == "/exit":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"exited"}')
            # Link can exit as the success handoff starts. Give /callback time to arrive.
            done = self.done_event

            def finish_exit() -> None:
                if self.__class__.result is None:
                    done.set()

            timer = threading.Timer(2, finish_exit)
            timer.daemon = True
            timer.start()
        else:
            self.send_response(404)
            self.end_headers()


def run_plaid_link_server(
    link_token: str,
    port: int = 4321,
    timeout_seconds: int = 300,
    open_browser: bool = True,
) -> tuple[str, dict[str, Any]] | None:
    """Launch local HTTP server, open browser, and await user completion."""
    done_event = threading.Event()
    _LinkCallbackHandler.link_token = link_token
    _LinkCallbackHandler.result = None
    _LinkCallbackHandler.done_event = done_event

    server: HTTPServer | None = None
    selected_port = port
    for p in range(port, port + 10):
        try:
            server = HTTPServer(("127.0.0.1", p), _LinkCallbackHandler)
            selected_port = p
            break
        except OSError:
            continue

    if server is None:
        raise RuntimeError(f"Could not bind local callback server on ports {port}-{port + 9}")

    url = f"http://127.0.0.1:{selected_port}"
    sys.__stdout__.write(f"Plaid Link: {url}\n")
    sys.__stdout__.flush()

    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    if open_browser:
        opened = webbrowser.open(url)
        if not opened:
            sys.__stdout__.write("The browser did not open. Use the Plaid Link line above.\n")
            sys.__stdout__.flush()

    try:
        finished = done_event.wait(timeout=timeout_seconds)
    finally:
        server.shutdown()
        server.server_close()

    if not finished:
        return None

    res = _LinkCallbackHandler.result
    if res and "public_token" in res:
        return res["public_token"], res.get("metadata", {})
    return None
