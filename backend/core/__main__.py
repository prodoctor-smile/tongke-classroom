import argparse
from getpass import getpass
import logging
from socketserver import ThreadingMixIn
import sys
from wsgiref.simple_server import WSGIServer, make_server

from backend.auth.accounts import initialize_admin

from .app import MIGRATION_DIRS, create_app, default_data_dir
from .db import Database
from .http import ApiError


class LocalServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True
    multithread = True


def main():
    parser = argparse.ArgumentParser(description="Tongke classroom backend")
    parser.add_argument("--data-dir", default=default_data_dir())
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init-admin")
    init.add_argument("--login", required=True)
    init.add_argument("--name", required=True)
    init.add_argument("--password-stdin", action="store_true")
    serve = commands.add_parser("serve")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--insecure-local-cookie", action="store_true")
    args = parser.parse_args()

    if args.command == "init-admin":
        if args.password_stdin:
            secret = sys.stdin.readline().removesuffix("\n").removesuffix("\r")
        else:
            secret = getpass("Admin password: ")
            if secret != getpass("Confirm password: "):
                parser.error("Passwords do not match.")
        db = Database(args.data_dir)
        db.migrate(MIGRATION_DIRS)
        try:
            admin = initialize_admin(db, args.login, args.name, secret)
        except ApiError as error:
            parser.exit(1, f"{error.code}: {error}\n")
        print(f"Administrator initialized: {admin['login']}")
        return

    logging.basicConfig(level=logging.INFO)
    app = create_app(args.data_dir, secure_cookie=not args.insecure_local_cookie)
    with make_server("127.0.0.1", args.port, app, server_class=LocalServer) as server:
        print(f"Tongke API: http://127.0.0.1:{server.server_port}/api/v1", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == "__main__":
    main()
