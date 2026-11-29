from dataclasses import dataclass
import logging
import re
import sqlite3

from .http import ApiError, Request, Response, forbidden, not_found


LOG = logging.getLogger(__name__)
API_PREFIX = "/api/v1"


@dataclass
class Route:
    method: str
    pattern: re.Pattern
    handler: object
    write: bool
    roles: tuple
    public: bool
    allow_temporary: bool
    json_body: bool


class Router:
    def __init__(self, database, authenticate, *, secure_cookie):
        self.database = database
        self.authenticate = authenticate
        self.secure_cookie = secure_cookie
        self.routes = []

    def add(self, method, path, handler, *, roles=(), public=False,
            allow_temporary=False, json_body=None):
        parts = []
        for part in (API_PREFIX + path).split("/"):
            parameter = re.fullmatch(r"\{([a-z_][a-z_0-9]*)\}", part)
            parts.append(f"(?P<{parameter[1]}>[^/]+)" if parameter else re.escape(part))
        write = method not in ("GET", "HEAD")
        self.routes.append(Route(
            method, re.compile("/".join(parts)), handler, write, roles, public,
            allow_temporary, write if json_body is None else json_body,
        ))

    def __call__(self, environ, start_response):
        try:
            response = self.dispatch(environ)
        except ApiError as error:
            response = error.response()
        except sqlite3.OperationalError as error:
            code = getattr(error, "sqlite_errorcode", 0) & 0xff
            if code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                response = ApiError(503, "SERVICE_BUSY", "数据库繁忙，请稍后重试").response()
                response.headers.append(("Retry-After", "1"))
            else:
                LOG.exception("Database operation failed")
                response = ApiError(500, "INTERNAL_ERROR", "服务暂时无法完成请求").response()
        except Exception:
            LOG.exception("Request failed")
            response = ApiError(500, "INTERNAL_ERROR", "服务暂时无法完成请求").response()
        return response.send(start_response)

    def dispatch(self, environ):
        method = environ["REQUEST_METHOD"]
        path = environ["PATH_INFO"]
        matches = [(route, route.pattern.fullmatch(path)) for route in self.routes]
        matches = [(route, match) for route, match in matches if match]
        for route, match in matches:
            if route.method == method:
                return self.handle(route, match.groupdict(), environ)
        if matches:
            response = ApiError(405, "METHOD_NOT_ALLOWED", "该路径不支持此请求方法").response()
            response.headers.append(("Allow", ", ".join(sorted({route.method for route, _ in matches}))))
            return response
        raise not_found()

    def handle(self, route, params, environ):
        request = Request(environ, secure_cookie=self.secure_cookie, database=self.database)
        if route.write:
            request.require_same_origin()
        if route.json_body:
            request.load_json()
        with self.database.transaction(write=route.write) as request.db:
            if not route.public:
                request.user = self.authenticate(request.db, request.session_token)
                if request.user is None:
                    raise ApiError(401, "AUTH_REQUIRED", "请先登录")
                if route.roles and request.user["role"] not in route.roles:
                    raise forbidden()
                if request.user["must_change_password"] and not route.allow_temporary:
                    raise ApiError(403, "PASSWORD_CHANGE_REQUIRED", "请先修改临时密码")
            result = route.handler(request, **params)
        return result if isinstance(result, Response) else Response(result)
