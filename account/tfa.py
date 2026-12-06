"""
Mandatory two-factor authentication (roadmap SEC-6).

Profiles with ``Capability.REQUIRE_2FA`` (all of them today, account/profiles.py) need
2FA turned on **and** a session that passed a 2FA check at login to:

- use any ``/api/admin/`` endpoint (``AdminRoleRequiredMiddleware``);
- see submissions and their results outside contests (``submission/views/oj.py``).

Activities: contests never require it; workshops and exams do (``contest_tfa_response``,
ROADMAP ACT-1), and a running exam asks one of 3 short codes instead (ACT-6b).

Error codes returned in the ``error`` field (the frontend reacts to them):

- ``tfa-setup-required``: the user has not turned 2FA on yet (go to Settings > Security);
- ``tfa-required``: 2FA is on but this session did not pass it (log in again).

Recovery codes: 10 one-time codes generated when 2FA is turned on, stored hashed in
``User.tfa_recovery_codes``; any of them is accepted instead of the TOTP at login.
"""
import hashlib
import hmac
import secrets
from importlib import import_module

from django.conf import settings
from otpauth import OtpAuth

from .profiles import Capability

SESSION_KEY = "tfa_verified"
SETUP_REQUIRED = "tfa-setup-required"
REQUIRED = "tfa-required"

RECOVERY_CODE_COUNT = 10
# No lookalike characters (I, l, 1, O, 0)
RECOVERY_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def _hash_code(code):
    normalized = code.replace("-", "").replace(" ", "").upper()
    return hmac.new(settings.SECRET_KEY.encode(), normalized.encode(), hashlib.sha256).hexdigest()


def generate_recovery_codes(user):
    """Replace the user's recovery codes; returns the plain codes (shown once). Caller saves."""
    codes = []
    for _ in range(RECOVERY_CODE_COUNT):
        raw = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(10))
        codes.append(f"{raw[:5]}-{raw[5:]}")
    user.tfa_recovery_codes = [_hash_code(c) for c in codes]
    return codes


def use_recovery_code(user, code):
    """Consume a recovery code. Saves the user when it matches."""
    if not code or not user.tfa_recovery_codes:
        return False
    digest = _hash_code(code)
    for stored in user.tfa_recovery_codes:
        if hmac.compare_digest(stored, digest):
            user.tfa_recovery_codes = [c for c in user.tfa_recovery_codes if c != stored]
            user.save(update_fields=["tfa_recovery_codes"])
            return True
    return False


def check_code(user, code):
    """
    ``(ok, used_recovery_code)``. A 6-digit code is checked as TOTP; anything else as a
    recovery code.
    """
    code = (code or "").strip()
    if not user.two_factor_auth or not user.tfa_token or not code:
        return False, False
    if code.isdigit() and len(code) == 6:
        return OtpAuth(user.tfa_token).valid_totp(code), False
    return use_recovery_code(user, code), True


def mark_verified(request):
    request.session[SESSION_KEY] = True


def requires_tfa(user):
    return user.is_authenticated and user.has_capability(Capability.REQUIRE_2FA)


def tfa_error(request):
    """``None`` when the request may go on, otherwise one of the error codes above."""
    user = request.user
    if not requires_tfa(user):
        return None
    if not user.two_factor_auth:
        return SETUP_REQUIRED
    # API key requests (APITokenAuthMiddleware) have no 2FA-verified session: refused here
    if getattr(request, "auth_method", "") == "api_key" or not request.session.get(SESSION_KEY):
        return REQUIRED
    return None


TFA_MESSAGES = {
    SETUP_REQUIRED: "Two-factor authentication is mandatory: turn it on in Settings > Security",
    REQUIRED: "Please login again with your two-factor code",
}


def tfa_error_response(error):
    from utils.api import JSONResponse
    return JSONResponse.response({"error": error, "data": TFA_MESSAGES[error]})


def contest_tfa_response(request, contest):
    """
    The 2FA answer for viewing the results of an activity: ``None`` when the request may
    go on, otherwise a response to return. Contests never need 2FA (the user's rule);
    workshops and exams do (ROADMAP ACT-1). During a running exam the 2FA app is not
    used: the student is asked one of 3 short codes from the exam sheet (ACT-6b).
    """
    from contest.activity import EXAM_CODE_REQUIRED, RESULT_CODE_COUNT, EXAM_CHALLENGE_SESSION_KEY, \
        exam_code_verified
    from django.utils.timezone import now
    from utils.constants import ContestStatus

    kind = contest.kind_info
    if not kind.requires_2fa:
        return None
    # The activity's admins (professors) use the 2FA app as everywhere else
    if kind.result_codes and contest.status == ContestStatus.CONTEST_UNDERWAY and \
            not request.user.is_contest_admin(contest):
        if exam_code_verified(request, contest, int(now().timestamp())):
            return None
        index = secrets.randbelow(RESULT_CODE_COUNT) + 1
        challenge = dict(request.session.get(EXAM_CHALLENGE_SESSION_KEY, {}))
        challenge[str(contest.id)] = index
        request.session[EXAM_CHALLENGE_SESSION_KEY] = challenge
        from utils.api import JSONResponse
        return JSONResponse.response({"error": EXAM_CODE_REQUIRED, "data": {"index": index}})
    error = tfa_error(request)
    return tfa_error_response(error) if error else None


def delete_user_sessions(user, keep_session_key=None):
    """Log the user out everywhere (e.g. after a 2FA reset). Caller saves the user."""
    store = import_module(settings.SESSION_ENGINE).SessionStore
    for key in list(user.session_keys):
        if key == keep_session_key:
            continue
        store(key).delete()
        user.session_keys.remove(key)


def reset_tfa(user):
    """Turn 2FA off so the user can set it up again. Caller saves and audits."""
    user.two_factor_auth = False
    user.tfa_token = None
    user.tfa_recovery_codes = []
    delete_user_sessions(user)
