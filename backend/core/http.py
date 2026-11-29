from dataclasses import dataclass, field
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
import json
import re
from urllib.parse import parse_qsl


SESSION_COOKIE = "tongke_session"
MAX_JSON_BYTES = 65_536


class ApiError(Exception):
    def __init__(self, status, code, message, details=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.details = details

    def response(self):
        error = {"code": self.code, "message": str(self)}
        if self.details is not None:
            error["details"] = self.details
        return Response({"error": error}, self.status)


def not_found():
    return ApiError(404, "NOT_FOUND", "未找到该资源")


def forbidden():
    return ApiError(403, "FORBIDDEN", "当前账号无权执行此操作")


@dataclass
class Response:
    data: object = None
    status: int = 200
    headers: list = field(default_factory=list)

    def send(self, start_response):
        body = b""
        headers = [*self.headers, ("Cache-Control", "no-store"),
                   ("X-Content-Type-Options", "nosniff")]
        if self.status != 204:
            body = json.dumps(self.data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            headers.extend([
                ("Content-Type", "application/json; charset=utf-8"),
                ("Content-Length", str(len(body))),
            ])
        start_response(f"{self.status} {HTTPStatus(self.status).phrase}", headers)
        return [body] if body else []


class Request:
    def __init__(self, environ, *, secure_cookie, database):
        self.environ = environ
        self.secure_cookie = secure_cookie
        self.database = database
        self.db = None
        self.user = None
        self.body = None
        self.body_stream = environ["wsgi.input"]
        try:
            pairs = parse_qsl(environ.get("QUERY_STRING", ""), keep_blank_values=True,
                              errors="strict", max_num_fields=30)
        except ValueError as error:
            raise ApiError(400, "VALIDATION_ERROR", "查询参数无效") from error
        self.query = dict(pairs)
        if len(self.query) != len(pairs):
            raise ApiError(400, "VALIDATION_ERROR", "查询参数不可重复")

    @property
    def session_token(self):
        try:
            cookie = SimpleCookie(self.environ.get("HTTP_COOKIE", "")).get(SESSION_COOKIE)
        except CookieError:
            return None
        if cookie and re.fullmatch(r"[A-Za-z0-9_-]{43}", cookie.value):
            return cookie.value
        return None

    def session_header(self, token="", *, max_age):
        cookie = SimpleCookie()
        cookie[SESSION_COOKIE] = token
        attributes = cookie[SESSION_COOKIE]
        attributes["path"] = "/"
        attributes["httponly"] = True
        attributes["samesite"] = "Lax"
        attributes["secure"] = self.secure_cookie
        attributes["max-age"] = max_age
        return "Set-Cookie", attributes.OutputString()

    def require_same_origin(self):
        origin = self.environ.get("HTTP_ORIGIN")
        site = self.environ.get("HTTP_SEC_FETCH_SITE")
        scheme = "https" if self.secure_cookie else self.environ["wsgi.url_scheme"]
        host = self.environ.get("HTTP_HOST", "").lower()
        if site not in (None, "same-origin", "none") or (
            origin is not None and origin.lower() != f"{scheme}://{host}"
        ):
            raise ApiError(403, "ORIGIN_FORBIDDEN", "请从同源网页提交请求")

    def load_json(self):
        content_type = self.environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "请求须使用 application/json")
        length = self.environ.get("CONTENT_LENGTH", "")
        if not re.fullmatch(r"[0-9]{1,16}", length):
            raise ApiError(400, "VALIDATION_ERROR", "请求正文长度无效")
        length = int(length)
        if length > MAX_JSON_BYTES:
            raise ApiError(413, "BODY_TOO_LARGE", "JSON 请求正文过大")
        raw = self.body_stream.read(length)
        try:
            if len(raw) != length:
                raise ValueError("Incomplete body")
            self.body = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError) as error:
            raise ApiError(400, "VALIDATION_ERROR", "请求须为有效的 JSON 对象") from error
        if not isinstance(self.body, dict):
            raise ApiError(400, "VALIDATION_ERROR", "请求须为 JSON 对象")
