"""
Append-only log of security-relevant events (roadmap SEC-7).

Use ``record(request, AuditKind.X, {...})``. Never put code, statements, passwords,
2FA codes or tokens in ``data``: ids and short labels only.
"""
import logging

from django.conf import settings
from django.db import models
from utils.models import JSONField

logger = logging.getLogger(__name__)


class AuditKind:
    LOGIN = "login"
    LOGIN_FAILED = "login_failed"
    LOGOUT = "logout"
    TFA_ENABLED = "tfa_enabled"
    TFA_DISABLED = "tfa_disabled"
    TFA_RESET = "tfa_reset"
    TFA_RECOVERY_CODE_USED = "tfa_recovery_code_used"
    SESSION_DELETED = "session_deleted"            # other sessions closed by a login (count only)
    SESSION_REFUSED = "session_refused"            # a login refused during an exam (reason only)
    SESSION_RESET = "session_reset"                # an activity admin closed a student's sessions (ids and count)
    SUBMISSION_VIEWED = "submission_viewed"       # by someone who is not its author
    TEST_CASE_DOWNLOADED = "test_case_downloaded"
    PROBLEM_EXPORTED = "problem_exported"
    PROBLEM_COPIED = "problem_copied"
    CONTEST_SUBMISSIONS_DOWNLOADED = "contest_submissions_downloaded"
    GROUP_CHANGED = "group_changed"                # create, edit, add or remove members (ids only)
    GROUP_SUBMISSIONS_VIEWED = "group_submissions_viewed"  # a professor listed a group's submissions
    ACTIVITY_SHEETS_PRINTED = "activity_sheets_printed"  # exam sheets with new codes (ids and counts only)
    ACTIVITY_CODE_CHECKED = "activity_code_checked"      # access or result code tried (ok or not, no code)
    CLARIFICATION_ANSWERED = "clarification_answered"    # ids and visibility only, never the text
    POINTS_SPENT = "points_spent"                        # a hint bought: ids, price and case name, never its content
    POINTS_REDEEMED = "points_redeemed"                  # a professor redeemed points: ids and amount, never the reason
    TEAM_CHANGED = "team_changed"                        # create, rename, members (ids only)
    ACTIVITY_IP_REPORT = "activity_ip_report"            # an admin downloaded or opened the IP report


class AuditEvent(models.Model):
    # Kept when the user is deleted (username stays in the row)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    username = models.TextField(null=True)
    kind = models.TextField(db_index=True)
    ip = models.TextField(null=True)
    user_agent = models.TextField(default="")
    data = JSONField(default=dict)
    create_time = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = "audit_event"
        ordering = ("-create_time",)

    def save(self, *args, **kwargs):
        # Append-only: an existing row is never rewritten
        if self.pk is not None:
            raise RuntimeError("AuditEvent rows are append-only")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError("AuditEvent rows are append-only")


def record(request, kind, data=None, user=None):
    """
    Store one event. ``user`` defaults to the logged-in user of ``request``.
    Logging must never break the request, so errors are only logged.
    """
    try:
        if user is None and request is not None and request.user.is_authenticated:
            user = request.user
        ip = None
        user_agent = ""
        if request is not None:
            ip = getattr(request, "ip", None) or request.META.get(settings.IP_HEADER, request.META.get("REMOTE_ADDR"))
            user_agent = request.META.get("HTTP_USER_AGENT", "")[:512]
        AuditEvent.objects.create(user=user, username=getattr(user, "username", None), kind=kind,
                                  ip=ip, user_agent=user_agent, data=data or {})
    except Exception:
        logger.exception("Could not record audit event %s", kind)
