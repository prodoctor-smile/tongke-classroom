"""Run the formal UI and API together for local deployment and validation."""
import argparse
import json
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from re import fullmatch
import ssl
from time import gmtime, monotonic
from uuid import uuid4
from wsgiref.simple_server import WSGIRequestHandler, make_server

from backend.core.__main__ import LocalServer
from backend.core.app import create_app
from web.serve import application


LOG = logging.getLogger("tongke.access")
API_AREAS = {
    "admin", "assessments", "auth", "classes", "feedback", "files", "health",
    "reports", "sessions", "submissions", "tasks", "transcripts",
}


class LocalRequestHandler(WSGIRequestHandler):
    def get_environ(self):
        environ = super().get_environ()
        if isinstance(self.connection, ssl.SSLSocket):
            environ["HTTPS"] = "on"
        return environ

    def log_message(self, *_args):
        # Raw request targets can contain student names or transcript searches.
        pass

    def log_error(self, *_args):
        LOG.warning("http_request_rejected")


def logged(app):
    def dispatch(environ, start_response):
        request_id = uuid4().hex
        started = monotonic()
        path = environ["PATH_INFO"].split("/")
        area = path[3] if path[:3] == ["", "api", "v1"] and len(path) > 3 else ""
        scope = "other_api" if path[1:2] == ["api"] else "web"
        if area in API_AREAS:
            scope = area
        method = environ["REQUEST_METHOD"]
        if not fullmatch(r"[A-Z]{3,12}", method):
            method = "UNKNOWN"

        def set_response(status, headers, exc_info=None):
            response = start_response(status, [*headers, ("X-Request-Id", request_id)], exc_info)
            LOG.info("request_id=%s method=%s area=%s status=%s elapsed_ms=%.1f",
                     request_id, method, scope, status.split()[0], (monotonic() - started) * 1000)
            return response

        return app(environ, set_response)
    return dispatch


def configure_logging(destination):
    handler = logging.StreamHandler()
    if destination is not None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(destination, maxBytes=5 * 1024 * 1024,
                                      backupCount=3, encoding="utf-8")
    formatter = logging.Formatter("%(asctime)sZ %(levelname)s %(name)s %(message)s",
                                  datefmt="%Y-%m-%dT%H:%M:%S")
    formatter.converter = gmtime
    handler.setFormatter(formatter)
    logging.basicConfig(level=logging.INFO, handlers=[handler])


def read_config(path):
    raw = json.loads(path.read_text(encoding="utf-8"))
    required = {"data_dir", "port", "log_file", "tls_certificate", "tls_private_key"}
    if not isinstance(raw, dict) or set(raw) != required:
        raise ValueError("Configuration must contain: " + ", ".join(sorted(required)))
    if type(raw["port"]) is not int or not 0 <= raw["port"] <= 65535:
        raise ValueError("port must be an integer between 0 and 65535")
    for key in required - {"port"}:
        value = raw[key]
        if value is None and key != "data_dir":
            continue
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{key} requires a nonempty path")
        raw[key] = (path.parent / value).resolve()
    if bool(raw["tls_certificate"]) != bool(raw["tls_private_key"]):
        raise ValueError("Provide both TLS paths or set both to null")
    return raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    args = parser.parse_args()
    try:
        config = read_config(args.config.resolve())
        tls = None
        if config["tls_certificate"] is not None:
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(config["tls_certificate"], config["tls_private_key"])
    except (OSError, ValueError) as error:
        parser.error(str(error))

    configure_logging(config["log_file"])
    app = logged(application(create_app(config["data_dir"], secure_cookie=tls is not None)))
    with make_server("127.0.0.1", config["port"], app, server_class=LocalServer,
                     handler_class=LocalRequestHandler) as server:
        scheme = "http"
        if tls is not None:
            server.socket = tls.wrap_socket(server.socket, server_side=True,
                                            do_handshake_on_connect=False)
            scheme = "https"
        url = f"{scheme}://127.0.0.1:{server.server_port}/"
        LOG.info("server_started url=%s", url)
        print(f"Tongke workbench: {url}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            LOG.info("server_stopped")


if __name__ == "__main__":
    main()
