"""
One connection per user (roadmap OPS-3).

When the user's profile has ``Capability.SINGLE_SESSION`` or the user takes part in an
activity that runs now and whose kind has ``single_session`` (contest/kinds.py: exams),
a new login does this:

- during an exam, if another session of the same user was active in the last
  ``EXAM_SESSION_IDLE_SECONDS``, the new login is **refused** (error ``session-busy``), so
  a second device cannot take over the exam. A student whose connection dropped can
  come back once the old session has been idle for that long, or the professor can
  reset the sessions from the admin panel (not built yet: say so in the task note);
- otherwise the other sessions are **closed** after the login succeeds, and each closed
  session is remembered for a day so its browser gets ``session-replaced`` instead of a
  plain "please login".

Every refusal and every closed session is audited (ids and counts only).
"""
from datetime import timedelta
from importlib import import_module

from django.conf import settings
from django.utils.timezone import now

from audit.models import AuditKind, record as audit
from utils.cache import cache

from .profiles import Capability

SESSION_BUSY = "session-busy"
SESSION_REPLACED = "session-replaced"
EXAM_SESSION_IDLE_SECONDS = 5 * 60
REPLACED_TTL_SECONDS = 24 * 60 * 60
REPLACED_KEY_PREFIX = "replaced_session:"
BUSY_MESSAGE = "Your account is open in another place during an exam. Close it or wait 5 minutes."
REPLACED_MESSAGE = "Your session was closed: you logged in from another place or an admin closed it"


def running_single_session_contest(user):
    """A running activity of ``user`` whose kind needs one connection, or None."""
    from contest.kinds import KINDS
    from contest.models import ActivityParticipant
    current = now()
    single = [k for k, kind in KINDS.items() if kind.single_session]
    participation = ActivityParticipant.objects.filter(
        user=user, contest__kind__in=single, contest__start_time__lte=current,
        contest__end_time__gte=current, contest__visible=True).select_related("contest").first()
    return participation.contest if participation else None


def _session_store():
    return import_module(settings.SESSION_ENGINE).SessionStore


def _last_activity(session_key):
    """Last activity of a stored session, or None when it no longer exists."""
    # An expired or missing session loads as an empty dict (same test as SessionManagementAPI)
    data = _session_store()(session_key)._session
    if not data:
        return None
    return data.get("last_activity")


def check_login_allowed(user):
    """
    ``(error_code, message)`` when this login must be refused, otherwise ``(None, None)``.
    Call before ``auth.login``. Only an exam refuses; the other cases close old sessions.
    """
    if getattr(user, "id", None) is None:
        return None, None
    if running_single_session_contest(user) is None:
        return None, None
    cutoff = now() - timedelta(seconds=EXAM_SESSION_IDLE_SECONDS)
    for key in user.session_keys:
        last = _last_activity(key)
        if last is not None and hasattr(last, "tzinfo") and last >= cutoff:
            return SESSION_BUSY, BUSY_MESSAGE
    return None, None


def is_single_session(user):
    if user.has_capability(Capability.SINGLE_SESSION):
        return True
    return running_single_session_contest(user) is not None


def close_other_sessions(request, user):
    """
    After a successful login: close every other session of ``user`` if the user needs one
    connection. ``request.session`` is the new session and is kept. Audits the count.
    """
    if not is_single_session(user):
        return 0
    store = _session_store()
    current = request.session.session_key
    closed = 0
    for key in list(user.session_keys):
        if key == current:
            continue
        store(key).delete()
        cache.set(REPLACED_KEY_PREFIX + key, True, REPLACED_TTL_SECONDS)
        user.session_keys.remove(key)
        closed += 1
    if closed:
        user.save(update_fields=["session_keys"])
        audit(request, AuditKind.SESSION_DELETED, {"reason": "login_elsewhere", "count": closed}, user=user)
    return closed


def reset_sessions(user):
    """
    Close every session of ``user`` (an activity admin resets them, e.g. to switch computers
    or team). The browsers get ``session-replaced``. Returns the number closed. Caller audits.
    """
    store = _session_store()
    closed = 0
    for key in list(user.session_keys):
        store(key).delete()
        cache.set(REPLACED_KEY_PREFIX + key, True, REPLACED_TTL_SECONDS)
        user.session_keys.remove(key)
        closed += 1
    if closed:
        user.save(update_fields=["session_keys"])
    return closed


def replaced_response_for(request):
    """
    For a request without a logged-in user: the error ``session-replaced`` when the cookie
    belongs to a session that was closed by a newer login (account/middleware.py).
    """
    key = request.COOKIES.get(settings.SESSION_COOKIE_NAME)
    if not key:
        return None
    if cache.get(REPLACED_KEY_PREFIX + key):
        return SESSION_REPLACED, REPLACED_MESSAGE
    return None
