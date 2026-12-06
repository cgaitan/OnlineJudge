from django.conf import settings
from django.db import connection
from django.utils.timezone import now
from django.utils.deprecation import MiddlewareMixin

from utils.api import JSONResponse
from account.models import User
from account.tfa import tfa_error, tfa_error_response
from account.single_session import replaced_response_for


class APITokenAuthMiddleware(MiddlewareMixin):
    def process_request(self, request):
        appkey = request.META.get("HTTP_APPKEY")
        if appkey:
            try:
                request.user = User.objects.get(open_api_appkey=appkey, open_api=True, is_disabled=False)
                request.csrf_processing_done = True
                request.auth_method = "api_key"
            except User.DoesNotExist:
                pass


class ReplacedSessionMiddleware(MiddlewareMixin):
    """
    A browser whose session was closed by a newer login (account/single_session.py) gets
    ``session-replaced`` on its next request, so the page can say why. The login call
    itself is never blocked, otherwise the user could not log in again.
    """
    EXEMPT_PATHS = ("/api/login",)

    def process_request(self, request):
        if request.user.is_authenticated or request.path_info.rstrip("/") in self.EXEMPT_PATHS:
            return None
        replaced = replaced_response_for(request)
        if replaced:
            code, message = replaced
            return JSONResponse.response({"error": code, "data": message})
        return None


class SessionRecordMiddleware(MiddlewareMixin):
    def process_request(self, request):
        request.ip = request.META.get(settings.IP_HEADER, request.META.get("REMOTE_ADDR"))
        if request.user.is_authenticated:
            session = request.session
            session["user_agent"] = request.META.get("HTTP_USER_AGENT", "")
            session["ip"] = request.ip
            session["last_activity"] = now()
            user_sessions = request.user.session_keys
            if session.session_key not in user_sessions:
                user_sessions.append(session.session_key)
                request.user.save()


class AdminRoleRequiredMiddleware(MiddlewareMixin):
    def process_request(self, request):
        path = request.path_info
        if path.startswith("/admin/") or path.startswith("/api/admin/"):
            if not (request.user.is_authenticated and request.user.is_admin_role()):
                return JSONResponse.response({"error": "login-required", "data": "Please login in first"})
            # The whole admin panel needs a 2FA-verified session (account/tfa.py)
            error = tfa_error(request)
            if error:
                return tfa_error_response(error)


class LogSqlMiddleware(MiddlewareMixin):
    def process_response(self, request, response):
        print("\033[94m", "#" * 30, "\033[0m")
        time_threshold = 0.03
        for query in connection.queries:
            if float(query["time"]) > time_threshold:
                print("\033[93m", query, "\n", "-" * 30, "\033[0m")
            else:
                print(query, "\n", "-" * 30)
        return response
