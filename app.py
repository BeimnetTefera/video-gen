"""The 20 Birr Studio: start the local web app.

    python app.py                 (or: python -m pipeline studio)
    python app.py --port 7861     if 7860 is taken

Opens http://127.0.0.1:7860. The server (pipeline/web/server.py) calls the same
pipeline functions as the CLI; the page lives in web/. It binds to 127.0.0.1
only, because the Setup page can write API keys to your local .env.
"""

from __future__ import annotations

import argparse
import socket
import sys
import threading
import webbrowser

HOST, PORT = "127.0.0.1", 7860


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((HOST, port))
            return True
        except OSError:
            return False


def main(open_browser: bool = True, port: int = PORT) -> int:
    if not port_free(port):
        print(f"Port {port} is already in use, probably by an older Studio window (or the old Gradio app).\n"
              f"Stop it with Ctrl+C in its terminal, or start this one on another port:\n"
              f"    python app.py --port {port + 1}")
        return 1

    import uvicorn

    from pipeline.web.server import create_app

    url = f"http://{HOST}:{port}"
    print(f"The 20 Birr Studio is running at {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    uvicorn.run(create_app(), host=HOST, port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Start the 20 Birr Studio web app.")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    a = ap.parse_args()
    sys.exit(main(open_browser=not a.no_browser, port=a.port))
