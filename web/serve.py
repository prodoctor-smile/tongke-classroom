"""Serve the formal frontend and the registered API on one loopback origin."""

import argparse
from pathlib import Path
from wsgiref.simple_server import make_server

from backend.core.__main__ import LocalServer
from backend.core.app import create_app, default_data_dir

WEB = Path(__file__).resolve().parent
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
}


def application(api):
    def dispatch(environ, start_response):
        url = environ["PATH_INFO"]
        if url.startswith("/api/"):
            return api(environ, start_response)
        if url in {"/", "/index.html", "/admin.html", "/teacher.html", "/student.html"}:
            path = WEB / "index.html"
        else:
            path = (WEB / url.lstrip("/")).resolve()
        allowed = (
            path in {WEB / "index.html", WEB / "styles.css"}
            or path.parent == WEB / "src" and path.suffix == ".js"
        )
        method = environ["REQUEST_METHOD"]
        if not allowed or not path.is_file():
            start_response("404 Not Found", [("Content-Type", "text/plain")])
            return [b"Not found"]
        if method not in {"GET", "HEAD"}:
            start_response("405 Method Not Allowed", [("Allow", "GET, HEAD")])
            return [b""]
        content = path.read_bytes()
        start_response("200 OK", [
            ("Content-Type", CONTENT_TYPES[path.suffix]),
            ("Content-Length", str(len(content))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
            ("Content-Security-Policy", "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"),
        ])
        return [content] if method == "GET" else [b""]
    return dispatch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", default=default_data_dir())
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    api = create_app(args.data_dir, secure_cookie=False)
    with make_server("127.0.0.1", args.port, application(api), server_class=LocalServer) as server:
        print(f"Tongke workbench: http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
